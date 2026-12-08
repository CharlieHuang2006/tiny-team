#!/usr/bin/env python3
"""s229_portguard -- run a tool so every serial port it opens releases DTR/RTS.

    python3 s229_portguard.py s214_run.py --set-dir ../实操测试数据/S2-29/in ...
    python3 s229_portguard.py --probe /dev/cu.usbserial-COORD 3

Why: opening /dev/cu.* asserts DTR and RTS, and on these boards that is the
auto-reset circuit (DTR -> GPIO0, RTS -> EN).  S2-27's first old-firmware run
held unit A in reset exactly that way (`va=-` on every case while B answered
normally); `s220_boundary._Console` was fixed to ``setDTR(False)`` /
``setRTS(False)`` right after the open.  This wrapper applies the same fix to
tools that are outside S2-29's boundary, without editing them:

  * ``serial.Serial(...)``   -> release right after the constructor returns
  * ``termios.tcsetattr()``  -> release on that fd (the os.open + termios tools
                                call it immediately after the open)

Both happen at the open, before the tool reads or writes a byte.  ``--probe``
opens a port the same way and prints what came back, so the before/after can be
compared instead of assumed.
"""
import fcntl
import os
import runpy
import sys
import termios
import time

TIOCMBIS, TIOCMBIC, TIOCM_DTR, TIOCM_RTS = 0x8004746C, 0x8004746B, 2, 4

# The boot banner of each board we may open.  `--probe` looks for these to tell
# "this open reset the board" from "this open was quiet".
BOOT_MARKERS = ("rst:0x", "POWERON_RESET", "===== chaos-run", "ESP-ROM:esp32",
                "MPYBOOT|")


def release(fd):
    """Deassert DTR and RTS on `fd`; True when the ioctl was applied."""
    try:
        if not os.isatty(fd):
            return False
        fcntl.ioctl(fd, TIOCMBIC, TIOCM_DTR | TIOCM_RTS)
        return True
    except OSError:
        return False


def boot_lines(lines):
    return [ln for ln in lines if any(m in ln for m in BOOT_MARKERS)]


def probe(port, seconds=3.0):
    """Open `port` the way s210_live/bb_dump do, print what the board said."""
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    sp = getattr(termios, "B115200")
    a = termios.tcgetattr(fd)
    a[0] = 0
    a[1] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0
    a[4] = sp
    a[5] = sp
    termios.tcsetattr(fd, termios.TCSANOW, a)
    buf, lines, end = b"", [], time.time() + seconds
    while time.time() < end:
        try:
            buf += os.read(fd, 8192)
        except OSError:
            time.sleep(0.05)
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            lines.append(line.decode("utf-8", "replace").rstrip("\r"))
        time.sleep(0.02)
    os.close(fd)
    return lines


def install():
    """Patch the two open paths; idempotent."""
    if getattr(termios, "_s229_release", False):
        return
    termios._s229_release = True
    orig = termios.tcsetattr

    def tcsetattr(fd, when, attrs):
        res = orig(fd, when, attrs)
        release(fd)
        return res

    termios.tcsetattr = tcsetattr
    try:
        import serial
    except ImportError:
        return
    orig_init = serial.Serial.__init__

    def __init__(self, *a, **k):
        orig_init(self, *a, **k)
        try:
            self.setDTR(False)
            self.setRTS(False)
        except Exception:                      # a port that has no lines
            pass

    serial.Serial.__init__ = __init__


def main(argv):
    if len(argv) > 1 and argv[0] in ("--probe", "--probe-release"):
        port = argv[1]
        seconds = float(argv[2]) if len(argv) > 2 else 3.0
        if port == "/dev/cu.usbmodem-X":
            raise SystemExit("refusing /dev/cu.usbmodem-X")
        if argv[0] == "--probe-release":
            install()                          # same path the tools get
        lines = probe(port, seconds)
        boots = boot_lines(lines)
        print("port=%s lines=%d boot_markers=%d" % (port, len(lines), len(boots)))
        for ln in boots[:6]:
            print("  BOOT| " + ln)
        for ln in lines[-6:]:
            print("  last| " + ln)
        return 0
    if len(argv) < 2:
        raise SystemExit(__doc__)
    tool = argv[0]
    if not os.path.isfile(tool):
        raise SystemExit("no such tool: %s" % tool)
    sys.argv = argv                         # argv[0] is the tool, as usual
    install()
    runpy.run_path(tool, run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
