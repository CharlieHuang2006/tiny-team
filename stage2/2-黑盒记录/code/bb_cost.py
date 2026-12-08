#!/usr/bin/env python3
"""bb_cost -- what the S2-06 read path costs, on the real link.

Three numbers, all measured after the fixes (S2-03 measured the write path
before them):

  1. one line, Mac write -> BBA ack, n >= 50: median / p95 / max;
  2. sustained writing with a window of unacknowledged messages (no artificial
     slowdown): how many lines per second actually reach the card;
  3. reading back: records per second through bb_fetch (paced dump).

    python3 bb_cost.py --n 50 --sustained 60 --read 200 \
        --out ../实操测试数据/S2-06-cost.txt
"""
import argparse
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bb_dump  # noqa: E402  (the Link lives here now)
import bb_fetch as F     # noqa: E402
import bb_model as M     # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--sustained", type=float, default=60.0)
    ap.add_argument("--window", type=int, default=8,
                    help="messages allowed in flight (acks, not seconds)")
    ap.add_argument("--read", type=int, default=200)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    link = bb_dump.Link(args.port)
    out = ["# S2-06 cost, %s (firmware build-s2-bb + build-s2-coord3)"
           % time.strftime("%Y-%m-%d %H:%M")]
    base = int(time.time() * 1000) % 1_000_000_000 + 500_000
    try:
        # ---- 1. one line at a time -------------------------------------
        lat = []
        for i in range(args.n):
            mid = base + i
            payload = b"[cost %03d] " % i + b"x" * 40
            frames = M.frames_for_payload(mid, int(time.time() * 1000),
                                          M.SRC_HEARTBEAT, M.KIND_LINE,
                                          payload)
            t0 = time.monotonic()
            for fr in frames:
                link.write(fr)
            acked = False
            t_end = t0 + 5.0
            while time.monotonic() < t_end:
                for line in link.read_lines():
                    if line.startswith("BBA|"):
                        try:
                            m = int(line.split("|")[1])
                        except (ValueError, IndexError):
                            continue
                        if m == mid:
                            acked = True
                if acked:
                    break
                time.sleep(0.005)
            if acked:
                lat.append(time.monotonic() - t0)
        lat.sort()
        if lat:
            p95 = lat[min(len(lat) - 1, int(round(len(lat) * 0.95)) - 1)]
            out.append("# single line (Mac write -> BBA ack): n=%d median=%.3f s "
                       "p95=%.3f s max=%.3f s"
                       % (len(lat), statistics.median(lat), p95, lat[-1]))
        else:
            out.append("# single line: no acknowledgements at all")

        # ---- 2. sustained, acks as the only brake ----------------------
        inflight = {}
        acked = 0
        sent = 0
        busy = 0
        next_id = base + 100_000
        t0 = time.monotonic()
        t_end = t0 + args.sustained
        while time.monotonic() < t_end:
            if len(inflight) < args.window:
                mid = next_id
                next_id += 1
                for fr in M.frames_for_payload(
                        mid, int(time.time() * 1000), M.SRC_HEARTBEAT,
                        M.KIND_LINE, b"[sust %06d] " % sent + b"y" * 30):
                    link.write(fr)
                inflight[mid] = time.monotonic()
                sent += 1
            for line in link.read_lines():
                if line.startswith("E_BUSY"):
                    busy += 1
                elif line.startswith("BBA|"):
                    try:
                        mid = int(line.split("|")[1])
                    except (ValueError, IndexError):
                        continue
                    if mid in inflight:
                        del inflight[mid]
                        acked += 1
            time.sleep(0.002)
        dt = time.monotonic() - t0
        out.append("# sustained %.0f s, window %d unacked: %d sent, %d acked, "
                   "%d still open, %d E_BUSY -> %.1f lines/s acked"
                   % (dt, args.window, sent, acked, len(inflight), busy,
                      acked / dt if dt else 0))

        # ---- 3. reading back ------------------------------------------
        end = bb_dump.query_status(link)
        frm = max(0, (end or 0) - args.read)
        n = (end or 0) - frm
        t0 = time.monotonic()
        res = F.fetch(link, frm, n, quiet=True)
        dt = time.monotonic() - t0
        out.append("# read-back %d records (seq %d..%d): %.1f s -> %.2f records/s, "
                   "%d fragments, first pass %d holes, repaired %d, missing %d"
                   % (n, frm, (end or 1) - 1, dt, len(res["records"]) / dt if dt else 0,
                      res["stats"]["lines"], res["stats"]["first_pass_missing"],
                      res["stats"]["recovered"], len(res["missing"])))
    finally:
        link.close()

    text = "\n".join(out) + "\n"
    open(args.out, "w", encoding="utf-8").write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
