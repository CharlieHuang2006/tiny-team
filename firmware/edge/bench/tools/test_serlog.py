"""Tests for serlog.py -- the recorder's promises, checked without a board.

T1  battery / AC parsing, because the guard depends on it
T2  classify(): ok vs silent vs host suspend, from (wall, monotonic) deltas
T3  a fast pty stream arrives byte-identical, with heartbeats in the sidecar
T4  a real 6 s data hole is written down as *silence*, not as a reader fault
T5  an hour's worth of bytes (5 MB) goes through without loss or backlog

T3-T5 need pyserial (system python has it): /usr/bin/python3 bench/tools/test_serlog.py
Run it from anywhere; the pty pair is local and no hardware is touched.
"""
import hashlib
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import serlog                                        # noqa: E402

fails = 0


def chk(ok, what, detail=""):
    global fails
    if not ok:
        fails += 1
    print("  %-4s %-62s %s" % ("ok" if ok else "FAIL", what, detail))


# --------------------------------------------------------------------------- T1
AC = """Now drawing from 'AC Power'
 -InternalBattery-0 (id=23986275)\t100%; charged; 0:00 remaining present: true
"""
BATT = """Now drawing from 'Battery Power'
 -InternalBattery-0 (id=23986275)\t58%; discharging; 20:00 remaining present: true
"""
CHG = """Now drawing from 'AC Power'
 -InternalBattery-0 (id=23986275)\t41%; charging; 1:12 remaining present: true
"""


def t1():
    print("T1  pmset parsing")
    o, r = serlog.batt_status(AC)
    chk(o is True and r == 0, "AC, charged", "on_ac=%s rem=%s" % (o, r))
    o, r = serlog.batt_status(BATT)
    chk(o is False and r == 20 * 3600,
        "battery: pmset prints HH:MM, so '20:00' is 20 h", "on_ac=%s rem=%s" % (o, r))
    o, r = serlog.batt_status(CHG)
    chk(o is True and r == 4320, "AC, charging 1:12", "on_ac=%s rem=%s" % (o, r))
    o, r = serlog.batt_status("garbage")
    chk(o is False and r is None, "garbage does not crash", "%s %s" % (o, r))


# --------------------------------------------------------------------------- T2
def t2():
    print("T2  classify(): who is at fault when nothing arrives")
    chk(serlog.classify(0.2, 0.2)[0] == "ok", "0.2 s of data flow is 'ok'")
    chk(serlog.classify(0.2, 3.0) == ("silent", 3.0),
        "3 s gap, clocks agree -> 'silent' (board quiet)")
    k, v = serlog.classify(1084.0, 0.2)
    chk(k == "suspend" and abs(v - 1083.8) < 0.01,
        "wall ran 1084 s, monotonic 0.2 s -> 'suspend'",
        "%.2f s" % v)



# --------------------------------------------------------------------------- pty
class Pty:
    """A pty pair: push bytes with write(); serlog opens .path and reads them."""

    def __init__(self):
        import tty
        self.mfd, self.sfd = os.openpty()
        self.path = os.ttyname(self.sfd)
        tty.setraw(self.sfd)

    def write(self, b):
        os.write(self.mfd, b)

    def close(self):
        for fd in (self.mfd, self.sfd):
            try:
                os.close(fd)
            except OSError:
                pass


def with_pty(dur, feed):
    """Run serlog.run() against a pty while feed(pty, deadline) pushes bytes.

    The feed waits for the "recorder attached" line, not for a sleep: pyserial's
    open() calls reset_input_buffer(), so anything written before the open
    completes is flushed on purpose (~1 KB, the pty queue).  On hardware that is
    invisible because attaching resets the chip anyway.
    """
    pty = Pty()
    tmp = tempfile.mkdtemp(prefix="serlog-test-")
    log = os.path.join(tmp, "out.log")
    out = {}

    def reader():
        out.update(serlog.run(pty.path, dur, log, ping=0.5, say=lambda *a: None))

    t = threading.Thread(target=reader)
    t.start()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5:
        try:
            if b"recorder attached" in open(log, "rb").read():
                break
        except OSError:
            pass
        time.sleep(0.01)
    try:
        feed(pty, time.monotonic() + max(dur - 0.8, 0.5))
    finally:
        t.join(dur + 10)
        pty.close()
    return log, out


def sha(b):
    return hashlib.sha256(b).hexdigest()


def t3():
    print("T3  fast stream, 4 s: every byte arrives, in order")
    payload = os.urandom(120000)

    def feed(pty, deadline):
        for i in range(0, len(payload), 4096):
            pty.write(payload[i:i + 4096])
            time.sleep(0.002)
        while time.monotonic() < deadline:
            time.sleep(0.05)

    log, out = with_pty(4, feed)
    got = open(log, "rb").read()
    body = got[got.find(b"=====\n") + 6:] if b"=====\n" in got else got
    chk(sha(body) == sha(payload), "sha256 of the record == sha256 of the stream",
        "%d bytes" % len(body))
    rec = open(log + ".rec").read()
    beats = rec.count("t=")
    chk(beats >= 4, "sidecar heartbeat kept ticking", "%d beats" % beats)
    chk("HOST SUSPEND" not in rec, "no false suspend reported")
    chk(out["suspend"] == 0.0, "counters agree with the sidecar")


def t4():
    print("T4  a 6 s hole is written down as silence, with the reader still alive")
    before, after = b"BEFORE " * 100, b"AFTER " * 100

    def feed(pty, deadline):
        pty.write(before)
        time.sleep(6.0)
        pty.write(after)
        while time.monotonic() < deadline:
            time.sleep(0.05)

    log, out = with_pty(9, feed)
    rec = open(log + ".rec").read()
    chk("# GAP data_age=5." in rec, "sidecar records the hole at the 5 s threshold")
    chk("reader_alive=1" in rec, "and says the recorder was reading, not asleep")
    chk(rec.count("t=") >= 8, "heartbeats continue *through* the hole",
        "%d beats" % rec.count("t="))
    chk(out["max_data_age"] >= 5.5, "max_data_age matches the hole",
        "%.1f s" % out["max_data_age"])
    got = open(log, "rb").read()
    chk(got.count(b"BEFORE") == 100 and got.count(b"AFTER") == 100,
        "both sides of the hole survived intact")


def t5():
    print("T5  an hour of bytes (5.0 MB) at once: no loss, no backlog")
    payload = os.urandom(5 * 1024 * 1024)

    def feed(pty, deadline):
        for i in range(0, len(payload), 65536):
            pty.write(payload[i:i + 65536])

    log, out = with_pty(6, feed)
    got = open(log, "rb").read()
    body = got[got.find(b"=====\n") + 6:] if b"=====\n" in got else got
    chk(sha(body) == sha(payload), "5 MB through a 0.2 s-timeout reader, intact",
        "%.1f MB" % (len(body) / 1e6))
    chk(out["elapsed"] < 8, "an hour of wire time replayed in seconds",
        "%.1f s wall" % out["elapsed"])


def main():
    print("serlog: the recorder's promises")
    t1()
    t2()
    try:
        import serial                                     # noqa: F401
    except ImportError:
        print("  SKIP  T3-T5 need pyserial (use /usr/bin/python3)")
    else:
        t3()
        t4()
        t5()
    print("%d failed" % fails)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
