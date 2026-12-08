#!/usr/bin/env python3
"""Offline half of the T-03 bench: what the Mac does, with no board involved.

For every (encoding, n, k) it prints the shard geometry the 254 B line allows,
the redundancy, and the encode / decode / whole-task cost measured over many
repetitions. Every number is checked against `tasks.make_mv`'s own reference
answer first, so a timing can never come from a broken path.
"""
import argparse
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "coded"))

import codec          # noqa: E402
import tasks          # noqa: E402

CONFIGS = [
    ("parity", 3, 2, False),
    ("vandermonde", 4, 2, False),
    ("vandermonde", 4, 2, True),
    ("direct", 2, 2, False),
    ("repeat", 3, 1, False),
]


def one_round(gen, task, n, k, w, reps):
    """Encode, decode from exactly k shards, and time each phase."""
    enc_ms, dec_ms, ok = [], [], True
    for _ in range(reps):
        t0 = time.perf_counter()
        shards = codec.encode_rows(task["blocks"], gen)
        t1 = time.perf_counter()
        answers = [codec.dot_rows(shard, task["x"]) for shard in shards]
        pairs = [(i, answers[i]) for i in range(k)]
        got = codec.assemble(codec.decode_results(gen, pairs, k, w))
        t2 = time.perf_counter()
        enc_ms.append((t1 - t0) * 1e3)
        dec_ms.append((t2 - t1) * 1e3)
        ok = ok and got == task["want"]
    return enc_ms, dec_ms, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--vec-len", type=int, default=4)
    ap.add_argument("--seed", type=int, default=20261128)
    ap.add_argument("--reps", type=int, default=200)
    args = ap.parse_args()

    print("vec-len=%d seed=%d reps=%d  line cap=%d B  P=%d"
          % (args.vec_len, args.seed, args.reps, tasks.LINE_MAX, tasks.P))
    print()
    head = ("%-12s n k  rows  line_B  n/k   local_ms  enc_ms  dec_ms  ok"
            % "encoding")
    print(head)
    print("-" * len(head))

    for kind, n, k, to_local in CONFIGS:
        if kind == "repeat":
            # (3,1) is the non-linear control: no matrix, the payload is the message
            payload = bytes(16)
            line = len(tasks.crc_request(999999, 63, payload))
            task = tasks.make_crc(args.seed, len(payload))
            t = []
            ok = True
            for _ in range(args.reps):
                t0 = time.perf_counter()
                copies = [task["want"]] * n
                got = codec.repetition_decode(copies)
                t.append((time.perf_counter() - t0) * 1e3)
                ok = ok and got == task["want"]
            print("%-12s %d %d  %4d  %6d  %.2f  -         -       %6.3f  %s"
                  % (kind, n, k, 1, line, n / k, statistics.median(t), ok))
            continue

        w = tasks.max_block_rows(args.vec_len, to_local=to_local)
        line = tasks.line_bytes(w, args.vec_len, to_local=to_local)
        task = tasks.make_mv(args.seed, args.vec_len, k, w)

        t = []
        for _ in range(args.reps):
            t0 = time.perf_counter()
            got = codec.dot_rows([r for b in task["blocks"] for r in b], task["x"])
            t.append((time.perf_counter() - t0) * 1e3)
            if got != task["want"]:
                print("local answer mismatch for %s" % kind)
                return 1

        if kind == "direct":
            print("%-12s %d %d  %4d  %6d  %.2f  %8.3f  -       -       -"
                  % (kind, n, k, w, line, n / k, statistics.median(t)))
            continue

        gen = codec.generator(kind, n, k)
        enc_ms, dec_ms, ok = one_round(gen, task, n, k, w, args.reps)
        print("%-12s %d %d  %4d  %6d  %.2f  %8.3f  %6.3f  %6.3f  %s"
              % (kind, n, k, w, line, n / k, statistics.median(t),
                 statistics.median(enc_ms), statistics.median(dec_ms), ok))

    print()
    print("rows  = rows per shard block; line_B = worst-case request length")
    print("dec_ms = decode of exactly k shards (encode+dot+decode for the coded rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
