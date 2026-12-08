#!/usr/bin/env python3
"""T-08 diagnostic: alternate one 238 B `cc` broadcast and one tiny `team_ping`
in the *same* 45 s session on the same mesh, and count what each gets back.

If `team_ping` is answered 100% while `cc` is not, the failure is tied to the
238 B message path, not to the root's `reason:201` retry cycle (which runs the
whole time in both cases).
"""
import os
import re
import select
import sys
import termios
import time

ROOT = "/dev/cu.usbserial-COORD"
CHILDREN = [("A", "/dev/cu.usbmodem-A"), ("B", "/dev/cu.usbmodem-B")]
LOG = "~/.cline/data/workspaces/chat/learning-loop/mini-team/测试/raw/T-08-dbg-boot.out"

PING = '{"kind":"task","task_type":"team_ping","to":"team"}'
GAP = 6.0
RUN_S = 48.0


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

    plan = [("cc", 54000), ("ping", 0), ("cc", 54001), ("ping", 0),
            ("cc", 54002), ("ping", 0)]
    cc_ids = [i for k, i in plan if k == "cc"]

    fds = {"coord": open_port(ROOT)}
    for name, path in CHILDREN:
        fds[name] = open_port(path)
    bufs = {k: "" for k in fds}
    sent = []
    task_seen = {}
    replies = []
    t0 = time.monotonic()
    idx = 0
    next_send = 5.0
    while time.monotonic() - t0 < RUN_S:
        el = time.monotonic() - t0
        if idx < len(plan) and el >= next_send:
            kind, cid = plan[idx]
            if kind == "cc":
                line = re.sub(r'"i":\d+', '"i":%d' % cid, base, count=1)
            else:
                line = PING
            os.write(fds["coord"], (line + "\n").encode())
            sent.append((round(el, 1), kind, cid, len(line.encode())))
            print("t=%5.1f >>> %-4s id=%s (%d B)" % (el, kind, cid, len(line.encode())), flush=True)
            idx += 1
            next_send = el + GAP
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
                if "mesh task" in ln:
                    kind = "ping" if "team_ping" in ln else ("cc" if '"t":"cc"' in ln else "?")
                    task_seen.setdefault(kind, []).append(round(time.monotonic() - t0, 1))
                    print("t=%5.1f task  %-4s on=%s" % (time.monotonic() - t0, kind, who), flush=True)
                if '"k":"r"' in ln:
                    m = re.search(r'"i":(\d+)', ln)
                    rid = int(m.group(1)) if m else None
                    kind = "cc" if rid in cc_ids else ("ping" if "unit" in ln else "other")
                    replies.append((round(time.monotonic() - t0, 1), kind, rid, who))
                    print("t=%5.1f <<< reply %-4s id=%s via=%s" % (time.monotonic() - t0, kind, rid, who), flush=True)
    print("--- summary ---", flush=True)
    print("sent:", sent, flush=True)
    n_cc_rep = sum(1 for r in replies if r[1] == "cc")
    n_ping_rep = sum(1 for r in replies if r[1] == "ping")
    print("cc  sent=%d replies=%d  tasks_seen=%d" % (len(cc_ids), n_cc_rep, len(task_seen.get("cc", []))), flush=True)
    print("ping sent=%d replies=%d tasks_seen=%d" % (len([1 for k, _ in plan if k == "ping"]),
                                                     n_ping_rep, len(task_seen.get("ping", []))), flush=True)
    for fd in fds.values():
        os.close(fd)


if __name__ == "__main__":
    main()
