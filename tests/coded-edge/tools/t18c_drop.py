#!/usr/bin/env python3
"""T-18c: the real drop - reset first, then dispatch while the board is booting.

T-17's P1 reset 50 ms *after* dispatch and the answer (75 ms) always won; this
one pulses RTS, waits for the child's own `rst:` line, and sends the shards from
that moment, so the board is genuinely down at dispatch time.

Both S3s answer every shard (the coordinator unicasts each request to both), so
losing one board should not cost any shard - what changes is `copies`: 2 becomes
1.  The per-trial `expect` block is computed from that rule before the run and
compared with the result, as T-18 §18c asks.

    python3 tools/t18c_drop.py --trials 5        # 5 per board per encoding = 20

Ports: dispatch.Link's whitelist; the reset is `esptool chip-id` (the same RTS
pulse bench.py uses).
"""
import argparse
import fcntl
import json
import os
import statistics
import struct
import subprocess
import sys
import termios
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "coded"))
sys.path.insert(0, HERE)

import codec          # noqa: E402
import dispatch       # noqa: E402
import matrix         # noqa: E402
import tasks          # noqa: E402
import t17_matrix as t17   # noqa: E402
from t18b_childrun import ChildReader, CHILD_A, CHILD_B   # noqa: E402

RAW = os.path.join(ROOT, "raw")


def pulse_reset(fd, hold=0.12):
    """Power-cycle the child through the serial control lines, holding the port.

    esptool cannot be used here: our reader owns the fd, esptool fails to open
    the port and returns in ~0.5 s without touching the chip (measured
    2026-11-28).  So pulse the auto-reset circuit ourselves: DTR clear -> IO0
    high (normal boot), RTS assert -> EN low, release -> the app runs.
    """
    TIOCM_DTR, TIOCM_RTS = 0x0002, 0x0004
    fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("i", TIOCM_DTR))
    fcntl.ioctl(fd, termios.TIOCMBIS, struct.pack("i", TIOCM_RTS))
    time.sleep(hold)
    fcntl.ioctl(fd, termios.TIOCMBIC, struct.pack("i", TIOCM_RTS))


def wait_boot_marker(reader, start_n, t0, timeout=6.0):
    """Block until the child prints a boot marker it did not have before."""
    while time.monotonic() - t0 < timeout:
        for line in reader.link.lines[start_n:]:
            if "rst:" in line or "ESP-ROM" in line or "boot:" in line:
                return True, line[:100], time.monotonic()
        time.sleep(0.05)
    return False, None, None



def one_trial(link, child_port, reader, enc, run, seed, timeout):
    n, k = matrix.N_K[enc]
    gen = codec.generator(enc, n, k)
    task = tasks.make_mv(seed, 4, k, t17.SMALL_ROWS)
    shards = codec.encode_rows(task["blocks"], gen)
    ids = dict((s, 9000 + 100 * run + s) for s in range(n))

    # The child answers every shard, so before the drop the expectation is:
    # every shard arrives, from the surviving board only (copies 1), decodable.
    expect = {"dropped_board_answers_all_shards": True,
              "arrived_expected": n, "copies_expected": 1,
              "outcome_expected": "decoded", "false_accept_expected": False}

    start_n = len(reader.link.lines)
    tr = time.monotonic()
    pulse_reset(reader.link.fd)
    seen, marker, t_marker = wait_boot_marker(reader, start_n, tr)

    t0 = time.monotonic()
    lines, sent_at = {}, {}
    for s in range(n):
        lines[s] = tasks.mv_request(ids[s], s, shards[s], task["x"])
        sent_at[s] = link.send(lines[s])
        time.sleep(0.15)
    col = dispatch.collect(link, ids, t17.SMALL_ROWS, t0, timeout, n, None, run,
                           "18c", lines, sent_at)
    d = matrix.decide(gen, dict((s, dispatch.cells_from_hex(v, t17.SMALL_ROWS))
                                for s, v in col["got"].items()), k, t17.SMALL_ROWS, "strict")
    check = tasks.check_mv(d["blocks"], task) if d["blocks"] else None
    t_k = col["times"][k - 1] - t0 if len(col["times"]) >= k else None

    rec_s = None
    t_wait = time.monotonic()
    # Recovery = this child's own `[ENOW] up` line after the reset.  A team_ping
    # would be answered by the *other* board, which is why the first version of
    # this measurement was meaningless (measured 2026-11-28).
    while time.monotonic() - t_wait < 30.0:
        if any("ENOW] up" in s for s in reader.link.lines[start_n:]):
            rec_s = round(time.monotonic() - t0, 2)
            break
        time.sleep(0.2)

    got_copies = {str(s): c for s, c in sorted(col["copies"].items())}
    result = {
        "profile": "esp-now-real", "scenario": "18c", "encoding": enc, "run": run,
        "seed": seed, "child": child_port, "n": n, "k": k,
        "reset_to_boot_marker_s": round(t_marker - tr, 3) if seen else None,
        "boot_marker": marker, "dispatch_at_s": round(t0 - tr, 2),
        "arrived": sorted(col["got"]), "arrived_n": len(col["got"]),
        "copies": got_copies, "outcome": d["outcome"], "why": d["why"],
        "decoded_ok": bool(check and check["ok"]),
        "false_accept": bool(check and d["blocks"] and not check["ok"]),
        "t_k_s": None if t_k is None else round(t_k, 4),
        "recovered_after_dispatch_s": rec_s,
        "expect": expect,
        "matched_expect": (len(col["got"]) == expect["arrived_expected"]
                           and all(c == 1 for c in got_copies.values())
                           and d["outcome"] == expect["outcome_expected"]
                           and not (check and d["blocks"] and not check["ok"])),
    }
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=5)
    ap.add_argument("--encodings", default="parity,vandermonde")
    ap.add_argument("--timeout", type=float, default=8.0)
    ap.add_argument("--prefix", default="T-18c")
    ap.add_argument("--pulse-test", action="store_true",
                    help="only check that the RTS pulse boots the app again")
    args = ap.parse_args()

    a = dispatch.Link(CHILD_A)
    ra = ChildReader(a, os.path.join(RAW, "%s-child-A.log" % args.prefix))
    ra.start()
    b = dispatch.Link(CHILD_B)
    rb = ChildReader(b, os.path.join(RAW, "%s-child-B.log" % args.prefix))
    rb.start()
    link = dispatch.Link(dispatch.HOST_PORT)
    out = {"trials": [], "cells": []}
    print("# T-18c real drop on %s" % link.port, flush=True)
    try:
        if args.pulse_test:
            for child, reader, tag in ((CHILD_A, ra, "A"), (CHILD_B, rb, "B")):
                n0 = len(reader.link.lines)
                pulse_reset(reader.link.fd)
                t0 = time.monotonic()
                found = None
                while time.monotonic() - t0 < 12.0:
                    if any("ENOW] up" in s for s in reader.link.lines[n0:]):
                        found = round(time.monotonic() - t0, 2)
                        break
                    time.sleep(0.1)
                print("pulse-test %s (%s): enow_up_after=%s"
                      % (tag, child, found), flush=True)
                time.sleep(3.0)
            return 0
        for child, reader, tag in ((CHILD_A, ra, "A"), (CHILD_B, rb, "B")):
            for enc in [e.strip() for e in args.encodings.split(",") if e.strip()]:
                rows = []
                for run in range(args.trials):
                    r = one_trial(link, child, reader, enc, run,
                                  t17.SEED0 + 500 + run, args.timeout)
                    rows.append(r)
                    print("18c %s %-11s run=%d boot=%ss dispatch@%ss arrived=%d copies=%s "
                          "outcome=%s rec=%ss match=%s"
                          % (tag, enc, run, r["reset_to_boot_marker_s"],
                             r["dispatch_at_s"], r["arrived_n"], r["copies"],
                             r["outcome"], r["recovered_after_dispatch_s"],
                             r["matched_expect"]), flush=True)
                    time.sleep(6.0)   # let the board finish booting before the next trial
                path = os.path.join(RAW, "%s-%s-%s.jsonl" % (args.prefix, tag, enc))
                with open(path, "w", encoding="utf-8") as f:
                    for r in rows:
                        f.write(json.dumps(r, sort_keys=True) + "\n")
                rec = [r["recovered_after_dispatch_s"] for r in rows
                       if r["recovered_after_dispatch_s"] is not None]
                out["cells"].append({
                    "child": child, "encoding": enc, "runs": len(rows),
                    "decoded_ok": sum(1 for r in rows if r["decoded_ok"]),
                    "false_accept": sum(1 for r in rows if r["false_accept"]),
                    "matched_expect": sum(1 for r in rows if r["matched_expect"]),
                    "copies": sorted({c for r in rows for c in r["copies"].values()}),
                    "recovered_median_s": round(statistics.median(rec), 2) if rec else None,
                    "file": os.path.relpath(path, ROOT),
                })
    finally:
        link.close()
        time.sleep(0.5)
        ra.close()
        rb.close()
        with open(os.path.join(RAW, "%s-summary.json" % args.prefix), "w",
                  encoding="utf-8") as f:
            json.dump(out, f, indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
