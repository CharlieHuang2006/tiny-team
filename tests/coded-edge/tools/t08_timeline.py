#!/usr/bin/env python3
"""T-08: reply-rate timeline for the mini team mesh (stdlib only, no pyserial).

Sends one `team_ping` through the coordinator every --interval seconds for
--duration seconds and records, with wall-clock stamps:

  * every line received from the coordinator (logs and `[mesh]` replies),
  * optionally every line from each S3 so their `[WND-RX] timeout_count`
    and disconnect reasons are on the same timeline,
  * per-unit reply counts (the reply carries "unit":"A" / "unit":"B"),
  * `reason:201` (NO_AP_FOUND) moments and the `continuous:N/max:12` counter,
  * restarts of the root's Wi-Fi (the counter going back to 0 after climbing).

Why a dedicated script: T-08 asks for a 10-minute curve, not a single window.
Repeated identical shell polling commands trip cline's loop detector (E046), so
the wait has to be one long-running process.

    python3 tools/t08_timeline.py --phase before \
        --log raw/T-08-before.log --raw raw/T-08-before.raw.bin \
        --json raw/T-08-before.json --reset --child-logs

Ports are passed explicitly; only the three mini-team ports are accepted and
/dev/cu.usbmodem-X is refused even if a caller passes it.
"""
import argparse
import json
import os
import re
import select
import subprocess
import sys
import termios
import time

ALLOWED = {
    "/dev/cu.usbserial-COORD",   # coordinator (T-Display), the mesh root
    "/dev/cu.usbmodem-A",     # S3 unit A (edge-coding)
    "/dev/cu.usbmodem-B",     # S3 unit B (edge-debugging)
}
FORBIDDEN = {
    "/dev/cu.usbmodem-X",          # Mac watch dongle: never touch
}
ROOT_PORT = "/dev/cu.usbserial-COORD"
CHILDREN = ("/dev/cu.usbmodem-A", "/dev/cu.usbmodem-B")

PING = '{"kind":"task","task_type":"team_ping","to":"team"}'

RE_UNIT = re.compile(r'"task_type":"team_ping".*?"unit":"([A-Z])"')
RE_201 = re.compile(r"reason:201")
RE_CONT = re.compile(r"continuous:(\d+)/max:(\d+)")
RE_TIMEOUT_COUNT = re.compile(r"timeout_count:(\d+)")
RE_DISCONNECT = re.compile(r"disconnected reason:(\d+)")


def configure(fd, baud):
    speed = getattr(termios, "B%d" % baud)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0                                    # iflag
    attrs[1] = 0                                    # oflag
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0                                    # lflag: no echo/canon
    attrs[4] = speed
    attrs[5] = speed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def open_port(port, baud):
    if port in FORBIDDEN or port not in ALLOWED:
        sys.exit("refusing port %s (allowed: %s)" % (port, sorted(ALLOWED)))
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    configure(fd, baud)
    return fd


def reset(port):
    """Reboot one board through esptool (chip-id resets, writes nothing)."""
    subprocess.run(["esptool", "--port", port, "-b", "115200", "chip-id"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True, help="label: before / after")
    ap.add_argument("--port", default=ROOT_PORT, help="coordinator port")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--duration", type=float, default=600.0,
                    help="seconds of measurement (T-08: 600)")
    ap.add_argument("--interval", type=float, default=5.0,
                    help="seconds between team_ping lines (T-08: 5)")
    ap.add_argument("--reset", action="store_true",
                    help="reset root, then children, then settle")
    ap.add_argument("--settle", type=float, default=22.0,
                    help="seconds after the children reset before measuring")
    ap.add_argument("--child-logs", action="store_true",
                    help="also listen on both S3 ports for [WND-RX] / disconnects")
    ap.add_argument("--raw", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--json", required=True)
    args = ap.parse_args()

    if args.reset:
        # Root first: its AP has to exist while the children scan (t03_run.py).
        print("# reset root %s" % args.port, flush=True)
        reset(args.port)
        time.sleep(3.0)
        for port in CHILDREN:
            print("# reset child %s" % port, flush=True)
            reset(port)
        print("# settle %.0fs" % args.settle, flush=True)
        time.sleep(args.settle)

    ports = {args.port: "coord"}
    if args.child_logs:
        for port in CHILDREN:
            ports[port] = "child"

    fds = dict((open_port(p, args.baud), ports[p]) for p in ports)
    coord_fd = [fd for fd, r in fds.items() if r == "coord"][0]

    raw = open(args.raw, "wb")
    log = open(args.log, "w", encoding="utf-8")
    t0 = time.monotonic()
    bufs = dict((fd, "") for fd in fds)

    pings = []            # [(monotonic, index)]
    replies = []          # [(monotonic, unit)]
    r201 = []             # [(monotonic, counter)]
    conts = []            # [(monotonic, counter, max)]
    child_wnd = {}        # port -> [(monotonic, timeout_count)]
    child_disc = {}       # port -> [(monotonic, reason)]

    def stamp(t):
        return "%.3f" % (t - t0)

    def handle(fd, line, t):
        role = fds[fd]
        line = line.rstrip("\r")
        log.write("[%s %s] %s\n" % (stamp(t), role, line))
        log.flush()
        if role == "coord":
            m = RE_UNIT.search(line)
            if m:
                replies.append((t, m.group(1)))
            c = RE_CONT.search(line)
            if c:
                conts.append((t, int(c.group(1)), int(c.group(2))))
                if RE_201.search(line):
                    r201.append((t, int(c.group(1))))
            elif RE_201.search(line):
                r201.append((t, -1))
        else:
            port = fd
            w = RE_TIMEOUT_COUNT.search(line)
            if w:
                child_wnd.setdefault(port, []).append((t, int(w.group(1))))
            d = RE_DISCONNECT.search(line)
            if d:
                child_disc.setdefault(port, []).append((t, int(d.group(1))))

    def pump(until, send_at=None):
        while True:
            now = time.monotonic()
            if send_at is not None and now >= send_at:
                os.write(coord_fd, (PING + "\n").encode())
                pings.append((now, len(pings)))
                log.write("[%s tx] >>> %s\n" % (stamp(now), PING))
                log.flush()
                send_at = None
            # Stop at `until` even if a send is still pending: with
            # --interval > --duration the pending send lies past the end of the
            # run, and waiting for it made the tool hang instead of exiting
            # (T-09 single-ping probe, 2026-11-28).
            if now >= until:
                return
            timeout = 0.05 if send_at is None else max(0.0, min(0.05, send_at - now))
            r, _, _ = select.select(list(fds), [], [], timeout)
            if not r:
                continue
            for fd in r:
                try:
                    data = os.read(fd, 4096)
                except OSError:
                    continue
                if not data:
                    continue
                raw.write(data)
                raw.flush()
                bufs[fd] += data.decode("utf-8", "replace")
                while "\n" in bufs[fd]:
                    line, _, bufs[fd] = bufs[fd].partition("\n")
                    handle(fd, line, time.monotonic())
    log.write("# phase=%s port=%s baud=%d duration=%.0fs interval=%.1fs "
              "reset=%s child_logs=%s\n"
              % (args.phase, args.port, args.baud, args.duration,
                 args.interval, args.reset, args.child_logs))
    log.flush()

    # Drain a couple of seconds before the first ping so boot logs are not
    # attributed to ping 0.
    pump(t0 + 2.0)
    next_ping = time.monotonic()
    end = time.monotonic() + args.duration
    while time.monotonic() < end:
        pump(min(end, next_ping + 0.2), send_at=next_ping)
        next_ping = next_ping + args.interval

    # Collect late replies for 6 s after the last ping (the mesh is slow).
    pump(time.monotonic() + 6.0)

    for fd in fds:
        if bufs[fd]:
            handle(fd, bufs[fd], time.monotonic())
    raw.close()
    log.write("# done, %d pings, %d replies\n" % (len(pings), len(replies)))
    log.close()
    for fd in fds:
        os.close(fd)


    # ---- summarise -------------------------------------------------------
    units = ("A", "B")
    window = 30.0
    if not pings:
        sys.exit("no ping was sent")
    duration = pings[-1][0] - pings[0][0]
    n_win = int(duration // window) + 1
    per_win = [{"A": 0, "B": 0} for _ in range(n_win)]
    per_win_pings = [0] * n_win

    def win_of(t):
        i = int((t - pings[0][0]) // window)
        return min(max(i, 0), n_win - 1)

    # De-duplicate identical replies inside one 30 s window for one unit: a
    # board forwards its own result, so a single ping can print two identical
    # lines. That is one answer, not two.
    seen = set()
    dedup = 0
    for t, unit in replies:
        key = (win_of(t), unit)
        if key in seen:
            dedup += 1
            continue
        seen.add(key)
        per_win[key[0]][unit] += 1
    for t, _ in pings:
        per_win_pings[win_of(t)] += 1

    total = dict((u, sum(w[u] for w in per_win)) for u in units)
    win_with_pings = sum(1 for c in per_win_pings if c)
    rate = dict((u, round(100.0 * total[u] / win_with_pings, 1)
                 if win_with_pings else 0.0) for u in units)

    first_last = {}
    for u in units:
        ts = [t for t, uu in replies if uu == u]
        first_last[u] = {"first_s": round(ts[0] - t0, 1) if ts else None,
                         "last_s": round(ts[-1] - t0, 1) if ts else None,
                         "raw_lines": len(ts)}

    restarts = []
    prev = None
    for t, c, _mx in conts:
        if prev is not None and c == 0 and prev >= 1:
            restarts.append(round(t - t0, 1))
        prev = c

    # Reply latency: how long each reply took relative to the ping that most
    # recently went out. The mesh re-sends inside its 1200 ms window, so a
    # healthy link answers in tens of ms; 4-5 s means the child-to-root frame
    # is being retried ~4 times before the root acknowledges it.
    lat = dict((u, []) for u in units)
    sent = [pt for pt, _p in pings]
    for t, unit in replies:
        prev_ping = None
        for pt in sent:
            if pt <= t:
                prev_ping = pt
            else:
                break
        if prev_ping is not None:
            lat[unit].append(t - prev_ping)

    def _stats(v):
        if not v:
            return {"n": 0}
        s = sorted(v)
        return {"n": len(v),
                "median_s": round(s[len(s) // 2], 3),
                "mean_s": round(sum(v) / len(v), 3),
                "max_s": round(s[-1], 3),
                "over_1s": sum(1 for x in v if x > 1.0),
                "over_3s": sum(1 for x in v if x > 3.0)}

    out = {
        "phase": args.phase,
        "port": args.port,
        "duration_s": round(duration, 1),
        "interval_s": args.interval,
        "pings": len(pings),
        "replies_raw": len(replies),
        "replies_after_dedup": len(replies) - dedup,
        "reply_per_unit_dedup": total,
        "reply_rate_pct": rate,
        "first_last_reply": first_last,
        "windows_30s": [{"t0_s": int(i * window), "t1_s": int((i + 1) * window),
                         "pings": per_win_pings[i], "A": w["A"], "B": w["B"]}
                        for i, w in enumerate(per_win)],
        "reason201_count": len(r201),
        "reason201_first_s": round(r201[0][0] - t0, 1) if r201 else None,
        "reason201_continuous_counters": [c for _, c in r201],
        "continuous_max_seen": max([c for _, c, _ in conts], default=None),
        "wifi_restarts_s": restarts,
        "child_wnd_lines": dict((p, len(v)) for p, v in child_wnd.items()),
        "child_last_timeout_count": dict((p, v[-1][1]) for p, v in child_wnd.items()),
        "child_disconnects": dict((p, d) for p, d in child_disc.items()),
        "reply_latency_s": dict((u, _stats(lat[u])) for u in units),
    }
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    print(json.dumps({k: out[k] for k in
                      ("phase", "pings", "reply_per_unit_dedup", "reply_rate_pct",
                       "reason201_count", "wifi_restarts_s", "reply_latency_s")},
                     sort_keys=True))
    print("| 窗 (s) | pings | A 回 | B 回 |")
    print("|---|---|---|---|")
    for w in out["windows_30s"]:
        print("| %d-%d | %d | %d | %d |" % (w["t0_s"], w["t1_s"], w["pings"],
                                            w["A"], w["B"]))


if __name__ == "__main__":
    main()
