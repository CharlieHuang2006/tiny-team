"""judge_serial -- the Mac end of the S2-05 wire.

One place that knows the ports, the pacing and how a reply is matched to a
request, so the vector replay, the bank run and the fault tests cannot each
invent their own dialect.

Ports are the three in the whitelist.  The capture dongle
/dev/cu.usbmodem-X is refused by name, not by pattern: opening it by
accident is how the last two sessions lost a board.

Frame builders are imported from judge_model, so the Mac and the board are
tested against one format, not two.
"""
import base64
import hashlib
import os
import time

import serial

import judge_model as J
import judge_final_model as JF

PORTS = {
    "A": "/dev/cu.usbmodem-A",
    "B": "/dev/cu.usbmodem-B",
    "coord": "/dev/cu.usbserial-COORD",
}
FORBIDDEN = "/dev/cu.usbmodem-X"

# The coordinator forwards at 8 frames/s (burst 12).  130 ms a frame is 7.7/s:
# under the budget with margin, so nothing is dropped for being early.
FRAME_GAP = 0.13


def check_port(path):
    if path == FORBIDDEN:
        raise RuntimeError("refusing %s: capture dongle, never touch" % path)
    if not os.path.exists(path):
        raise RuntimeError("port %s is not present" % path)
    return path


class Link:
    def __init__(self, port, baud=115200, echo=None):
        self.path = check_port(port)
        self.ser = serial.Serial(self.path, baud, timeout=0.2)
        self.echo = echo          # callable(line) for raw evidence logs
        self.lines = []           # every line seen, in order
        self.dropped_busy = 0

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _remember(self, line):
        self.lines.append(line)
        if self.echo:
            self.echo(line)

    def drain(self, seconds=0.3):
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.readline(0.05)

    def readline(self, timeout=0.5):
        self.ser.timeout = max(0.02, timeout)
        raw = self.ser.readline()
        if not raw:
            return None
        line = raw.decode("ascii", "replace").rstrip("\r\n")
        if not line:
            return None
        if line.startswith("E_BUSY"):
            self.dropped_busy += 1
        self._remember(line)
        return line

    def send(self, line, allow_long=False):
        if isinstance(line, bytes):
            data = line if line.endswith(b"\n") else line + b"\n"
        else:
            text = line if line.endswith("\n") else line + "\n"
            data = text.encode("ascii")
        if len(data) > J.MAX_LINE and not allow_long:
            raise ValueError("line is %d B, limit %d" % (len(data), J.MAX_LINE))
        self.ser.write(data)
        self.ser.flush()

    def send_frames(self, frames, gap=FRAME_GAP):
        for i, fr in enumerate(frames):
            self.send(fr)
            if i + 1 < len(frames):
                time.sleep(gap)

    def wait_for(self, prefix, timeout=5.0, req=None, extras=None):
        """First line that starts with one of prefix (and carries req)."""
        if isinstance(prefix, str):
            prefix = (prefix,)
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = self.readline(min(0.5, max(0.02, deadline - time.time())))
            if line is None:
                continue
            if not line.startswith(tuple(prefix)):
                if extras is not None:
                    extras.append(line)
                continue
            if req is not None:
                parts = line.split("|")
                if len(parts) < 2 or parts[1] != str(req):
                    if extras is not None:
                        extras.append(line)
                    continue
            return line
        return None


def reset_and_capture(port, hold=0.25, seconds=8.0):
    """Pulse the reset line and collect what the board says while booting.

    The point is the ``rst:`` line: a board that was reset proves it, and a
    verdict that arrives while its judge is rebooting is not allowed to be a
    PASS.  Returns (lines, saw_rst).
    """
    check_port(port)
    s = serial.Serial(port, 115200, timeout=0.2)
    # Opening the port can itself toggle the line state and reset the chip;
    # swallow whatever that produced, so the rst: line we report is the one
    # our pulse caused and not an accident of opening the file.
    deadline = time.time() + 0.4
    while time.time() < deadline:
        s.readline()
    s.setDTR(False)
    s.setRTS(True)
    time.sleep(hold)
    s.setRTS(False)
    lines = []
    deadline = time.time() + seconds
    saw = False
    while time.time() < deadline:
        raw = s.readline()
        if not raw:
            continue
        line = raw.decode("ascii", "replace").rstrip("\r\n")
        if not line:
            continue
        lines.append(line)
        if "rst:0x" in line or "POWERON" in line:
            saw = True
        if "===== chaos-run" in line:
            break
    s.close()
    return lines, saw


def arm_bad_verdict(link, unit, n, verdict="FAIL"):
    link.send("ASJ|%s|%s|%d" % (verdict, unit, n))


def arm_corrupt(link):
    link.send("ASC|corrupt")


def _receipt_in(lines, req):
    """The ASFR for req, if one of the already-read lines carries it."""
    for line in lines:
        if not line.startswith("ASFR|"):
            continue
        try:
            rec = JF.parse_receipt(line + "\n")
        except JF.FrameError:
            continue
        if rec["req"] == req:
            return rec
    return None


def judge_once_bb(link, req, task, case, data, timeout=8.0,
                  receipt_timeout=4.5, tries=3):
    """S2-07: one submission, the paired reply AND the card's receipt.

    The reply and the receipt are two different facts and are timed apart:
    "Mac sent -> final verdict" is what a user waits for, "Mac sent -> bb_seq"
    is what it costs to be able to prove the label.  Returns

        (reply dict|None, receipt dict|None, t_reply_s|None, t_receipt_s|None,
         extras)

    receipt is None when no receipt came back for that req within
    receipt_timeout -- the caller must then write bb_seq=null and unlogged,
    never a number.  A missing receipt is retried with the *same* req: B keeps
    one record per req, so a retry can recover a lost frame but can never
    create a second record or a second verdict.
    """
    frames = J.frames_for_submission(req, task, case, data)
    extras = []
    last = (None, None, None, None, extras)
    for _ in range(tries):
        extras = []
        link.drain(0.02)
        t0 = time.time()
        link.send_frames(frames)
        line = link.wait_for(("ASR|", "ASM|"), timeout=timeout, req=req,
                             extras=extras)
        t_reply = time.time() - t0
        if line is None:
            last = (None, None, None, None, extras)
            continue
        reply = parse_reply(line)
        receipt = _receipt_in(extras, req)
        t_receipt = None
        if receipt is not None:
            t_receipt = time.time() - t0
        else:
            deadline = time.time() + receipt_timeout
            while time.time() < deadline:
                got = link.readline(min(0.3, max(0.02, deadline - time.time())))
                if got is None:
                    continue
                if got.startswith("ASFR|"):
                    try:
                        rec = JF.parse_receipt(got + "\n")
                    except JF.FrameError:
                        extras.append(got)
                        continue
                    if rec["req"] == req:
                        receipt = rec
                        t_receipt = time.time() - t0
                        break
                extras.append(got)
        last = (reply, receipt, t_reply, t_receipt, extras)
        if receipt is not None:
            break
    return last



def parse_reply(line):
    return J.parse(line + "\n" if not line.endswith("\n") else line)


def judge_once(link, req, task, case, data, timeout=8.0, tries=2):
    """Send one submission and return the paired reply (dict) or None.

    A timeout is retried once with the *same* request id: the board answers at
    most once per id, so a retry can never produce two verdicts for one
    submission -- it can only recover a frame the forwarding budget dropped.
    """
    frames = J.frames_for_submission(req, task, case, data)
    for _ in range(tries):
        extras = []
        link.drain(0.02)
        link.send_frames(frames)
        line = link.wait_for(("ASR|", "ASM|"), timeout=timeout, req=req,
                             extras=extras)
        if line is not None:
            return parse_reply(line)
    return None


def upload(link, lib_bytes, bank=1, timeout=30.0, tries=3):
    """ASU + AS2 -> ASUOK / ASE, retried once or twice on silence.

    The transport has no per-frame acknowledgement: one lost fragment leaves
    the assembly incomplete with no error at all.  A whole-transfer retry is
    the cheapest repair and cannot grade anything twice -- the board either
    committed an image (and answers) or did not.
    """
    sha = hashlib.sha256(lib_bytes).hexdigest()
    chunks = [lib_bytes[i:i + J.CHUNK] for i in range(0, len(lib_bytes), J.CHUNK)]
    frames = [J._line(["ASU", bank, len(lib_bytes), sha])]
    for i, c in enumerate(chunks):
        frames.append(J._line(["AS2", bank, i, len(chunks),
                               base64.b64encode(c).decode("ascii")]))
    line = None
    extras = []
    for _ in range(tries):
        link.send_frames(frames)
        line = link.wait_for(("ASUOK|", "ASE|"), timeout=timeout, extras=extras)
        if line is not None:
            break
    return sha, len(frames), line, extras


def sync(link, bank=1, timeout=40.0, tries=3):
    extras = []
    line = None
    for _ in range(tries):
        link.send("ASY|%d" % bank)
        line = link.wait_for(("ASYOK|", "ASE|"), timeout=timeout, extras=extras)
        if line is not None:
            break
    return line, extras


def status(link, timeout=3.0):
    seen = []
    link.send("ASL|")
    deadline = time.time() + timeout
    while time.time() < deadline and len(seen) < 2:
        line = link.readline(0.3)
        if line and line.startswith("ASL|"):
            seen.append(line)
    return seen


def readback(link, timeout=20.0):
    extras = []
    link.send("ASV|")
    line = link.wait_for("ASV|", timeout=timeout, extras=extras)
    return line, extras


def spoof_index(link, lib_bytes, bank=1, rounds=3, gap=0.2):
    """Pose as B from the Mac: ASU is not its header, ASS is -- so try both.

    The console refuses ASS outright (E_SPOOF); this proves the refusal and
    that A's index does not change.
    """
    sha = hashlib.sha256(lib_bytes).hexdigest()
    chunks = [lib_bytes[i:i + J.CHUNK] for i in range(0, len(lib_bytes), J.CHUNK)]
    got = []
    for _ in range(rounds):
        link.send(J._line(["ASS", bank, len(lib_bytes), sha]))
        time.sleep(gap)
        for i, c in enumerate(chunks[:3]):
            link.send(J._line(["AS2", bank, i, len(chunks),
                               base64.b64encode(c).decode("ascii")]))
            time.sleep(gap)
        time.sleep(0.2)
    deadline = time.time() + 1.0
    while time.time() < deadline:
        line = link.readline(0.2)
        if line is None:
            break
        got.append(line)
    return got

