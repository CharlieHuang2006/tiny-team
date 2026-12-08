#!/usr/bin/env python3
"""bb_bench -- what one recorded line costs, on the real link.

Two numbers are wanted: how long one line takes from "Mac writes it" to "card
has it" (ack), and how many lines a second the chain can take when they are
sent back to back.  Both are measured, not estimated.

    python3 bb_bench.py --n 40 --out ../实操测试数据/S2-03-cost.txt
"""
import argparse
import statistics
import time

import bb_live
import bb_model as M


def one(link, mid, payload, timeout=3.0):
    frames = M.frames_for_payload(mid, int(time.time() * 1000),
                                  M.SRC_HEARTBEAT, M.KIND_LINE, payload)
    t0 = time.monotonic()
    for fr in frames:
        link.write(fr)
    t_end = t0 + timeout
    while time.monotonic() < t_end:
        for line in link.read_lines():
            if line.startswith("BBA|"):
                try:
                    m = int(line.split("|")[1])
                except (ValueError, IndexError):
                    continue
                if m == mid:
                    return time.monotonic() - t0
        time.sleep(0.005)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--burst", type=int, default=20)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    link = bb_live.Link(args.port)
    base = int(time.time() * 1000) % 2_000_000_000 + 9000
    payloads = [("[bench %04d] " % i).encode() + b"x" * 40 for i in range(args.n)]
    out = ["# S2-03 cost, %s" % time.strftime("%Y-%m-%d %H:%M")]
    try:
        lat = []
        for i, p in enumerate(payloads):
            dt = one(link, base + i, p)
            if dt is not None:
                lat.append(dt)
        lat.sort()
        if lat:
            out.append("# single line (Mac write -> ack): n=%d median=%.3f s "
                       "p95=%.3f s max=%.3f s"
                       % (len(lat), statistics.median(lat),
                          lat[min(len(lat) - 1, int(len(lat) * 0.95))], lat[-1]))
        else:
            out.append("# single line: no acknowledgements")

        # burst: send N messages without waiting, then time the last ack
        ids = []
        t0 = time.monotonic()
        for i in range(args.burst):
            mid = base + 10000 + i
            ids.append(mid)
            for fr in M.frames_for_payload(mid, int(time.time() * 1000),
                                           M.SRC_HEARTBEAT, M.KIND_LINE,
                                           ("[burst %03d] " % i).encode() + b"y" * 30):
                link.write(fr)
        done = set()
        t_end = t0 + 30.0
        while time.monotonic() < t_end and len(done) < len(ids):
            for line in link.read_lines():
                if line.startswith("BBA|"):
                    try:
                        m = int(line.split("|")[1])
                    except (ValueError, IndexError):
                        continue
                    if m in ids:
                        done.add(m)
            time.sleep(0.005)
        dt = time.monotonic() - t0
        out.append("# burst: %d messages in %.2f s -> %.1f lines/s (acked %d)"
                   % (len(ids), dt, len(done) / dt if dt else 0, len(done)))
        avg = sum(140 + len(p) for p in payloads) / len(payloads)
        out.append("# bytes per record: %.1f B average (140 B header + payload)"
                   % avg)
    finally:
        link.close()

    text = "\n".join(out) + "\n"
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
