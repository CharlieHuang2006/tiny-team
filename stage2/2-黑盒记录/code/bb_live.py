#!/usr/bin/env python3
"""bb_live -- the real link: heartbeat lines -> coordinator -> B -> card.

Why this is not `bb_forward.py --live` tacked on: the card is written by a
board that can be reset, so "the bytes left the Mac" is not "the line is
recorded".  Every message is acknowledged with ``BBA|<msg_id>|<seq>`` (seq -1
means "already written, not written twice"), and the file offset only moves
past lines whose messages have all been acknowledged.  A message that was sent
and not acknowledged is sent again after a restart; B remembers the last
msg_id it wrote, so a retry cannot produce a duplicate record.

Wire, Mac side:

    out: BB1|<msg>|<t_host>|<src>|<kind>|<i>|<n>|<b64>\\n   (128-byte chunks)
    in : BBA|<msg>|<seq>        acknowledgement
         BBD|<seq>|<i>|<n>|<b64>   dump payload (bb_dump.py)
         BBX|<from>|<sent>         dump finished
         everything else           ignored

    python3 bb_live.py --port /dev/cu.usbserial-COORD \\
        --heartbeat ../../00-状态/心跳.md --state bb_live.state.json --seconds 1800

Only the three whitelisted ports are accepted; /dev/cu.usbmodem-X is
refused even if passed explicitly.
"""
import base64
import hashlib
import json
import os
import select
import sys
import termios
import time

import bb_model as M

ALLOWED = {
    "/dev/cu.usbserial-COORD",   # coordinator (T-Display)
    "/dev/cu.usbmodem-A",     # S3 unit A (edge-coding)
    "/dev/cu.usbmodem-B",     # S3 unit B (edge-debugging)
}
FORBIDDEN = {"/dev/cu.usbmodem-X"}

RETRY_S = 2.5
MAX_PENDING = 200


class Refused(RuntimeError):
    pass


def configure(fd, baud):
    speed = getattr(termios, "B%d" % baud)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0
    attrs[1] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0
    attrs[4] = speed
    attrs[5] = speed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def load_state(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            st = json.load(f)
    except FileNotFoundError:
        return dict(offset=0, consumed=0, prefix_sha256=hashlib.sha256(b"").hexdigest(),
                    next_msg_id=1, pending=[])
    for k in ("offset", "consumed", "prefix_sha256", "next_msg_id", "pending"):
        if k not in st:
            raise ValueError("state %s has no %r" % (path, k))
    return st


def save_state(path, st):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def check_prefix(data, st):
    off = int(st["offset"])
    if off > len(data):
        raise Refused("heartbeat is %d B, state says %d: truncated or replaced"
                      % (len(data), off))
    if hashlib.sha256(data[:off]).hexdigest() != st["prefix_sha256"]:
        raise Refused("the first %d bytes changed since the last run" % off)


def frames_for(entry):
    return M.frames_for_payload(int(entry["id"]), int(entry["t_host"]),
                                int(entry["src"]), M.KIND_LINE,
                                base64.b64decode(entry["payload_b64"]))


class Link:
    def __init__(self, port, baud=115200):
        if port in FORBIDDEN or port not in ALLOWED:
            raise SystemExit("refusing port %s (allowed: %s)"
                             % (port, sorted(ALLOWED)))
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        configure(self.fd, baud)
        self.buf = b""

    def write(self, data: bytes):
        """Write everything, waiting for the UART to drain when it is full.

        The fd is non-blocking (so reads never stall), which means a burst of
        frames can hit EAGAIN; losing that byte would silently corrupt a frame.
        """
        view = memoryview(data)
        deadline = time.monotonic() + 30.0
        while view:
            try:
                n = os.write(self.fd, view)
                if n <= 0:
                    raise OSError("serial write returned %d" % n)
                view = view[n:]
            except BlockingIOError:
                # Keep reading while we wait: the coordinator prints acks and
                # dumps on the same wire, and if its TX fills up it stops
                # reading its console -- then our writes stall forever.  This
                # deadlock is why the writer must also drain the reader.
                r, _, _ = select.select([self.fd], [], [], 0.05)
                if r:
                    try:
                        self.buf += os.read(self.fd, 4096)
                    except BlockingIOError:
                        pass
                if time.monotonic() > deadline:
                    raise TimeoutError("serial write stalled for 30 s")

    def read_lines(self):
        out = []
        while True:
            r, _, _ = select.select([self.fd], [], [], 0)
            if not r:
                break
            try:
                chunk = os.read(self.fd, 4096)
            except BlockingIOError:
                break
            if not chunk:
                break
            self.buf += chunk
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            out.append(line.decode("utf-8", "replace"))
        return out

    def close(self):
        os.close(self.fd)


def run(port, heartbeat, state_path, seconds, dump_path=None, quiet=False):
    st = load_state(state_path)
    link = Link(port)
    t_end = time.monotonic() + seconds
    last_save = 0.0
    stats = dict(sent=0, acked=0, resends=0, last_seq=None, pending=0)
    dump = []

    def log(*a):
        if not quiet:
            print(*a, flush=True)

    try:
        while time.monotonic() < t_end:
            with open(heartbeat, "rb") as f:
                data = f.read()
            check_prefix(data, st)

            off = int(st["consumed"])
            chunk = data[off:]
            cut = chunk.rfind(b"\n")
            if cut >= 0:
                pos = off
                now_ms = int(time.time() * 1000)
                for line in chunk[:cut + 1].split(b"\n")[:-1]:
                    start = pos
                    pos += len(line) + 1
                    if not line.strip():
                        st["consumed"] = pos
                        continue
                    if len(st["pending"]) >= MAX_PENDING:
                        break
                    st["pending"].append(dict(
                        id=int(st["next_msg_id"]), t_host=now_ms,
                        src=M.SRC_HEARTBEAT,
                        payload_b64=base64.b64encode(line).decode("ascii"),
                        start_off=start, end_off=pos, last=0.0))
                    st["next_msg_id"] = int(st["next_msg_id"]) + 1
                    st["consumed"] = pos

            now = time.monotonic()
            sent_this = 0
            for e in list(st["pending"]):
                if sent_this >= 1 or now - float(e.get("last", 0.0)) < RETRY_S:
                    continue
                for fr in frames_for(e):
                    link.write(fr)
                    time.sleep(0.005)
                if e.get("last", 0.0):
                    stats["resends"] += 1
                e["last"] = now
                stats["sent"] += 1
                sent_this += 1

            for line in link.read_lines():
                if line.startswith("BBA|"):
                    try:
                        mid, seq = (int(x) for x in line.split("|")[1:3])
                    except (ValueError, IndexError):
                        continue
                    # Acknowledgements are cumulative: the board writes in the
                    # order the Mac sends, so an ack for id N also proves every
                    # smaller id is on the card.  Without this, one lost
                    # broadcast ack keeps a message pending forever and the Mac
                    # resends it while the board de-duplicates it.
                    for e in list(st["pending"]):
                        if int(e["id"]) <= mid:
                            st["pending"].remove(e)
                            stats["acked"] += 1
                    if seq >= 0:
                        stats["last_seq"] = seq
                elif line.startswith("BBD|") and dump_path:
                    dump.append(line)

            # The offset may only pass lines whose messages are all acked.
            st["offset"] = min([int(e["start_off"]) for e in st["pending"]] +
                               [int(st["consumed"])])
            st["prefix_sha256"] = hashlib.sha256(
                data[:int(st["offset"])]).hexdigest()
            stats["pending"] = len(st["pending"])

            if now - last_save > 0.5:
                save_state(state_path, st)
                last_save = now
                log("live: sent %(sent)d acked %(acked)d resend %(resends)d "
                    "pending %(pending)d seq %(last_seq)s" % stats)
            time.sleep(0.9 if sent_this else 0.15)
    finally:
        if dump_path:
            with open(dump_path, "w", encoding="ascii") as f:
                f.write("\n".join(dump))
                if dump:
                    f.write("\n")
        save_state(state_path, st)
        link.close()

    return stats


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(description="live heartbeat forwarder")
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--heartbeat", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--seconds", type=float, default=1800.0)
    ap.add_argument("--dump", help="also collect BBD lines into this file")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    try:
        s = run(args.port, args.heartbeat, args.state, args.seconds,
                dump_path=args.dump, quiet=args.quiet)
    except Refused as e:
        print("REFUSING: %s" % e, file=sys.stderr)
        return 3
    print(json.dumps(s, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

