#!/usr/bin/env python3
"""bb_flood -- the overload regression: push frames hard and prove the
coordinator keeps reading.

The failure this exists for: under a burst the coordinator stopped reading its
console (it kept printing tick logs) and the whole link wedged.  The fix is a
forwarding budget with explicit E_BUSY drops, not a slower Mac, so the test has
to be a *flood*:

  * send frames as fast as the link allows for --seconds;
  * count E_BUSY lines (drops are allowed and expected -- the Mac retries);
  * after the flood, prove the link still works: one ordinary message must be
    acknowledged, and the port must still deliver bytes.

    python3 bb_flood.py --seconds 600 --out ../实操测试数据/S2-03-flood.txt
"""
import argparse
import re
import time

import bb_live
import bb_model as M
import bb_run_vectors as R
import bb_verify as V


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--seconds", type=float, default=600.0)
    ap.add_argument("--rate", type=float, default=60.0,
                    help="frames per second to inject")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    link = bb_live.Link(args.port)
    payload = b"[flood] " + b"x" * 60
    mid = 1_500_000_000
    sent = 0
    busy = 0
    rejects = 0
    bytes_in = 0
    rx = []                 # ([RX] counter lines, S2-06 hang triage)
    last_rx_t = None
    t0 = time.monotonic()
    interval = 1.0 / args.rate
    next_t = t0

    try:
        while time.monotonic() - t0 < args.seconds:
            mid += 1
            for fr in M.frames_for_payload(mid, int(time.time() * 1000),
                                           M.SRC_HEARTBEAT, M.KIND_LINE, payload):
                link.write(fr)
                sent += 1
            for line in link.read_lines():
                bytes_in += len(line) + 1
                last_rx_t = time.monotonic()
                if line.startswith("E_BUSY"):
                    busy += 1
                elif line.startswith("E_REJECT"):
                    rejects += 1
                elif line.startswith("[RX]"):
                    # S2-06 triage: bytes climbs while the flood is running ->
                    # the console still reads; flat bytes with pend pinned ->
                    # data arrives and nobody drains it; flat bytes and pend 0
                    # -> nothing reached the chip (bridge, not firmware).
                    rx.append((time.monotonic() - t0, line.strip()))
            next_t += interval
            delay = next_t - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.monotonic()

        # after the flood: a plain message must still get through
        probe = mid + 1
        probe_payload = b"[flood-probe] alive"
        frames = M.frames_for_payload(probe, int(time.time() * 1000),
                                      M.SRC_HEARTBEAT, M.KIND_LINE, probe_payload)
        ok = False
        for _ in range(6):
            for fr in frames:
                link.write(fr)
            t_end = time.monotonic() + 3
            while time.monotonic() < t_end:
                for line in link.read_lines():
                    bytes_in += len(line) + 1
                    if line.startswith("BBA|") and str(probe) in line:
                        ok = True
                if ok:
                    break
                time.sleep(0.05)
            if ok:
                break
        seq_next = R.query_status(link)
        got = R.dump_exact(link, max(0, seq_next - 5), 5)
        raw = R.join_records(got, max(0, seq_next - 5), 5)
    finally:
        link.close()

    recs, tail = M.parse_records(raw)
    res = V.verify(raw, prev0=None, seq0=max(0, seq_next - 5))

    lines = ["# S2-03 flood regression, %s" % time.strftime("%Y-%m-%d %H:%M"),
             "# injected %.0f frames/s for %.0f s: %d frames"
             % (args.rate, args.seconds, sent),
             "# E_BUSY lines: %d   E_REJECT lines: %d   bytes read back: %d"
             % (busy, rejects, bytes_in),
             "# after the flood: probe acked=%s, dump of last records verified=%s"
             % (ok, res["ok"]),
             "# (drops are the designed answer to overload; the Mac retries them)"]
    if rx:
        def bytes_of(s):
            try:
                return int(s.split("bytes=")[1].split()[0])
            except (IndexError, ValueError):
                return -1
        gaps = [b[0] - a[0] for a, b in zip(rx, rx[1:])]
        lines.append("# [RX] samples: %d, first %s, last %s"
                     % (len(rx), rx[0][1], rx[-1][1]))
        lines.append("# [RX] gaps between samples: min %.1f s, max %.1f s (5 s expected)"
                     % (min(gaps) if gaps else -1, max(gaps) if gaps else -1))
        lines.append("# [RX] bytes %d -> %d over %.0f s"
                     % (bytes_of(rx[0][1]), bytes_of(rx[-1][1]), rx[-1][0]))
    else:
        lines.append("# [RX] samples: none - the coordinator did not print its counter")

    text = "\n".join(lines) + "\n"
    open(args.out, "w").write(text)
    print(text)
    return 0 if ok and res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
