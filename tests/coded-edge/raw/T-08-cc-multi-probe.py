#!/usr/bin/env python3
"""T-08 diagnostic: send N `cc` lines with a gap, on all three consoles, and
report per-id whether the child received it (`mesh task`) and whether a reply
came back (`{"k":"r"`).  Single line works; the question is what a *sequence*
of 238 B broadcasts does to the mesh window."""
import os
import re
import select
import sys
import termios
import time

ROOT = "/dev/cu.usbserial-COORD"
CHILDREN = [("A", "/dev/cu.usbmodem-A"), ("B", "/dev/cu.usbmodem-B")]
LOG = "~/.cline/data/workspaces/chat/learning-loop/mini-team/测试/raw/T-08-dbg-boot.out"

N = int(os.environ.get("N", "3"))
GAP = float(os.environ.get("GAP", "1.5"))
FIRST_ID = int(os.environ.get("FIRST_ID", "52000"))
RUN_S = float(os.environ.get("RUN_S", "45"))


def open_port(path, baud=115200):
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    speed = getattr(termios, "B%d" % baud)
    a = termios.tcgetattr(fd)
    a[0] = 0
    a[1] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0
    a[4] = speed
    a[5] = speed
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd


def main():
    base = None
    with open(LOG, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.search(r">>> (\{\"t\":\"cc\".*)$", line.rstrip("\r\n"))
            if m:
                base = m.group(1)
                break
    if base is None:
        sys.exit("no cc line in %s" % LOG)
    ids = [FIRST_ID + k for k in range(N)]

    fds = {"coord": open_port(ROOT)}
    for name, path in CHILDREN:
        fds[name] = open_port(path)
    bufs = {k: "" for k in fds}
    sent_at = {}
    task_seen = {}
    reply_seen = {}
    t0 = time.monotonic()
    next_send = 5.0
    while time.monotonic() - t0 < RUN_S:
        el = time.monotonic() - t0
        if next_send is not None and el >= next_send and len(sent_at) < N:
            idx = len(sent_at)
            line = re.sub(r'"i":\d+', '"i":%d' % ids[idx], base, count=1)
            os.write(fds["coord"], (line + "\n").encode())
            sent_at[ids[idx]] = el
            print("t=%5.1f >>> id=%d (%d B)" % (el, ids[idx], len(line.encode())), flush=True)
            next_send = el + GAP if idx + 1 < N else None
        r, _, _ = select.select(list(fds.values()), [], [], 0.02)
        for fd in r:
            who = [k for k, v in fds.items() if v == fd][0]
            try:
                data = os.read(fd, 8192).decode("utf-8", "replace")
            except OSError:
                continue
            bufs[who] += data
            while "\n" in bufs[who]:
                ln, _, bufs[who] = bufs[who].partition("\n")
                ln = ln.rstrip("\r")
                if '"k":"r"' in ln:
                    m = re.search(r'"i":(\d+)', ln)
                    if m and int(m.group(1)) in ids:
                        reply_seen.setdefault(int(m.group(1)), (round(time.monotonic() - t0, 2), who))
                        print("t=%5.1f <<< reply id=%s by=%s" % (time.monotonic() - t0, m.group(1), who), flush=True)
                elif who != "coord" and "mesh task" in ln:
                    m = re.search(r'"i":(\d+)', ln)
                    if m and int(m.group(1)) in ids:
                        task_seen.setdefault(int(m.group(1)), (round(time.monotonic() - t0, 2), who))
                        print("t=%5.1f task  id=%s on=%s" % (time.monotonic() - t0, m.group(1), who), flush=True)
                elif "WND-RX" in ln and who != "coord":
                    pass
    print("--- summary ---", flush=True)
    for i in ids:
        print("id=%d sent=%s task=%s reply=%s" % (i, sent_at.get(i), task_seen.get(i), reply_seen.get(i)), flush=True)
    for fd in fds.values():
        os.close(fd)


if __name__ == "__main__":
    main()
