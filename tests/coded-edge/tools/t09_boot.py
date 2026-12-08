#!/usr/bin/env python3
"""T-09: capture the coordinator's boot log *including* the reset.

`t08_timeline.py --reset` resets the board and then sleeps 22 s before it opens
the ports, so the boot banner (and the T-08 patch line "root 固定拓扑：...")
is never in its log.  This script keeps the port open and pulls the ESP32's EN
line low through RTS for 0.25 s, so the whole boot is captured.

    python3 tools/t09_boot.py --port /dev/cu.usbserial-COORD \
        --raw raw/T-09-boot.raw.bin --log raw/T-09-boot.log --duration 25

Stdlib only (no pyserial).  Only the three mini-team ports are accepted and
/dev/cu.usbmodem-X is refused.
"""
import argparse
import fcntl
import os
import select
import struct
import subprocess
import sys
import termios
import time

ALLOWED = {
    "/dev/cu.usbserial-COORD",   # coordinator (T-Display), mesh root
    "/dev/cu.usbmodem-A",     # S3 unit A (edge-coding)
    "/dev/cu.usbmodem-B",     # S3 unit B (edge-debugging)
}
FORBIDDEN = {
    "/dev/cu.usbmodem-X",          # Mac watch dongle: never touch
}


def configure(fd, baud):
    speed = getattr(termios, "B%d" % baud)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0                                    # iflag
    attrs[1] = 0                                    # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0                                    # lflag
    attrs[4] = speed
    attrs[5] = speed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--reset-mode", choices=("esptool", "rts", "none"),
                    default="esptool",
                    help="esptool chip-id (hard reset) or RTS->EN toggle")
    ap.add_argument("--hold", type=float, default=0.25,
                    help="seconds to hold EN low (--reset-mode rts)")
    ap.add_argument("--duration", type=float, default=25.0,
                    help="seconds to listen after the reset")
    ap.add_argument("--raw", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()

    if args.port in FORBIDDEN or args.port not in ALLOWED:
        sys.exit("refusing port %s (allowed: %s)" % (args.port, sorted(ALLOWED)))

    if args.reset_mode == "esptool":
        # Same reset the other T-xx tools use: chip-id reads the ROM id and
        # leaves the chip in normal boot.  Takes ~1 s; mesh_init prints a few
        # seconds later, so the patch line is still inside the window.
        subprocess.run(["esptool", "--port", args.port, "-b", str(args.baud),
                        "chip-id"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=False)

    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    configure(fd, args.baud)
    raw = open(args.raw, "wb")
    log = open(args.log, "w")
    log.write("# port=%s baud=%d reset=%s duration=%.1fs\n"
              % (args.port, args.baud, args.reset_mode, args.duration))
    log.flush()

    if args.reset_mode == "rts":
        # A plain open asserts DTR and RTS; on the ESP32 auto-reset circuit
        # RTS->EN and DTR->GPIO0, so opening the port already holds the chip in
        # reset in download mode.  Release DTR first (GPIO0 high = boot from
        # flash), then RTS (EN high = start) and the whole boot is captured.
        both = struct.pack("i", termios.TIOCM_DTR | termios.TIOCM_RTS)
        fcntl.ioctl(fd, termios.TIOCMBIS, both)
        time.sleep(args.hold)
        fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("i", termios.TIOCM_DTR))
        time.sleep(0.05)
        fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("i", termios.TIOCM_RTS))
    else:
        # Board is already running: just deassert the lines we asserted on open
        # so it is not held in reset while we listen.
        both = struct.pack("i", termios.TIOCM_DTR | termios.TIOCM_RTS)
        fcntl.ioctl(fd, termios.TIOCMBIC, both)

    t0 = time.time()
    end = t0 + args.duration
    buf = b""
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if not r:
            continue
        try:
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            continue
        if not chunk:
            continue
        raw.write(chunk)
        raw.flush()
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            log.write("[%8.3f] %s\n" % (time.time() - t0,
                                        line.decode("utf-8", "replace")))
            log.flush()
    if buf:
        log.write("[%8.3f] %s\n" % (time.time() - t0, buf.decode("utf-8", "replace")))
    log.write("# done, %d raw bytes\n" % raw.tell())
    log.close()
    raw.close()
    termios.tcflush(fd, termios.TCIOFLUSH)
    os.close(fd)


if __name__ == "__main__":
    main()
