#!/usr/bin/env python3
"""T-07: one serial session that sends `team_ping` then one `edge_compute`.

T-07 step 3 compares the restored firmware against T-01 ("all three reply ok")
and then checks `edge_compute` is back to its old behaviour (old firmware answers
with the TinyML `ok`, which is what the original firmware always did - recorded,
not a fault).

Same port whitelist as serial_probe.py: only the three mini-team ports, and
/dev/cu.usbmodem-X is refused even if passed explicitly.

Every received byte goes to --raw untouched (T-07 wants raw bytes in
raw/T-07-ping.txt); --log gets the same stream split per line with timestamps
and the two TX lines.
"""
import argparse
import os
import select
import sys
import termios
import time

ALLOWED = {
    "/dev/cu.usbserial-COORD",   # coordinator (T-Display)
    "/dev/cu.usbmodem-A",     # S3 unit A (edge-coding)
    "/dev/cu.usbmodem-B",     # S3 unit B (edge-debugging)
}
FORBIDDEN = {
    "/dev/cu.usbmodem-X",
}

PING = '{"kind":"task","task_type":"team_ping","from":"logos","to":"team"}'
EDGE = ('{"kind":"task","task_type":"edge_compute","from":"logos",'
        '"to":"coordinator","op":"poisson_cdf","n":3,"m":2.5}')


def configure(fd, baud):
    speed = getattr(termios, "B%d" % baud)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0  # iflag
    attrs[1] = 0  # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL  # cflag
    attrs[3] = 0  # lflag
    attrs[4] = speed  # ispeed
    attrs[5] = speed  # ospeed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True)
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--settle", type=float, default=15.0,
                    help="seconds to listen before the first send")
    ap.add_argument("--gap", type=float, default=20.0,
                    help="seconds between team_ping and edge_compute")
    ap.add_argument("--tail", type=float, default=25.0,
                    help="seconds to listen after edge_compute")
    ap.add_argument("--raw", required=True)
    ap.add_argument("--log", required=True)
    args = ap.parse_args()

    if args.port in FORBIDDEN or args.port not in ALLOWED:
        sys.exit("refusing port %s (allowed: %s)"
                 % (args.port, sorted(ALLOWED)))

    fd = os.open(args.port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    configure(fd, args.baud)
    raw = open(args.raw, "wb")
    log = open(args.log, "w")
    log.write("# port=%s baud=%d settle=%.1fs gap=%.1fs tail=%.1fs\n"
              % (args.port, args.baud, args.settle, args.gap, args.tail))
    log.write("# start=%s\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
    log.flush()

    t0 = time.time()
    buf = b""

    def pump(until):
        nonlocal buf
        while time.time() < until:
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
                log.write("[%8.3f] RX %r\n" % (time.time() - t0, line))
                log.flush()

    def send(line, label):
        payload = (line + "\n").encode()
        os.write(fd, payload)
        log.write("[%8.3f] TX %s %r\n" % (time.time() - t0, label, payload))
        log.flush()

    pump(t0 + args.settle)
    send(PING, "team_ping")
    pump(time.time() + args.gap)
    send(EDGE, "edge_compute")
    pump(time.time() + args.tail)

    if buf:
        log.write("[%8.3f] RX(partial) %r\n" % (time.time() - t0, buf))
    log.write("# done, %d raw bytes\n" % raw.tell())
    log.close()
    raw.close()
    termios.tcflush(fd, termios.TCIOFLUSH)
    os.close(fd)


if __name__ == "__main__":
    main()
