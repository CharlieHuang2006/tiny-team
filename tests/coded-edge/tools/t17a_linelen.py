#!/usr/bin/env python3
"""T-17a: the console line cap, measured on the board.

240 B must be answered; 241 B and 254 B must come back as `E_TOO_LONG` with
`limit:240` and must never be executed.  Lengths are exact: a filler key `p` is
appended to the request, which is safe because coded_op's co_parse only reads
the keys it knows (`edge/core/coded_op.c:215-260`).

    python3 tools/t17a_linelen.py --log raw/T-17a-linelen.log

Ports: dispatch.Link's whitelist (the 121101 widget is refused by it).
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "coded"))

import codec          # noqa: E402
import dispatch       # noqa: E402
import matrix         # noqa: E402
import tasks          # noqa: E402


def make_line(target, tid, task, shard):
    """A valid mv request padded to exactly `target` bytes."""
    base = tasks.mv_request(tid, shard, task["blocks"][shard], task["x"])
    pad = target - len(base) - len(',"p":""')
    if pad < 0:
        raise SystemExit("base line is already %d B, cannot fit %d" % (len(base), target))
    line = base[:-1] + ',"p":"' + "a" * pad + '"}'
    assert len(line.encode()) == target, (len(line.encode()), target)
    return line


def probe(link, line, target, timeout):
    n0 = len(link.lines)
    t0 = time.monotonic()
    link.send(line)
    reps = []
    for t, r in link.pump(t0 + timeout):
        reps.append({"dt": round(t - t0, 3), "reply": r})
    fresh = link.lines[n0:]
    answered = next((r["reply"] for r in reps
                     if r["reply"].get("k") == "r" and "v" in r["reply"]), None)
    too_long = next((s for s in fresh if "E_TOO_LONG" in s), None)
    limit = None
    if too_long:
        try:
            obj = json.loads(too_long[too_long.find("{"):])
            limit = obj.get("limit")
        except ValueError:
            limit = None
    return {"bytes": target, "replies": reps, "answered": answered,
            "too_long_line": too_long, "limit": limit,
            "other": [s for s in fresh if "E_TOO_LONG" not in s][-4:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=dispatch.HOST_PORT)
    ap.add_argument("--log", required=True)
    ap.add_argument("--lengths", default="240,241,254")
    ap.add_argument("--timeout", type=float, default=6.0)
    args = ap.parse_args()

    lengths = [int(x) for x in args.lengths.split(",")]
    n, k = matrix.N_K["parity"]
    gen = codec.generator("parity", n, k)
    task = tasks.make_mv(20261128, 4, k, 4)
    shards = codec.encode_rows(task["blocks"], gen)

    link = dispatch.Link(args.port)
    ok_all = True
    with open(args.log, "w", encoding="utf-8") as f:
        f.write("# T-17a line-length probe port=%s mac=%s lengths=%s\n"
                % (link.port, link.mac, lengths))
        try:
            for i, target in enumerate(lengths):
                line = make_line(target, 8100 + i, task, 0)
                res = probe(link, line, target, args.timeout)
                if target <= 240:
                    good = res["answered"] is not None
                    verdict = "answered" if good else "NO REPLY (want a cc reply)"
                else:
                    good = (res["too_long_line"] is not None and res["limit"] == 240
                            and res["answered"] is None)
                    verdict = ("E_TOO_LONG limit=%s" % res["limit"] if res["too_long_line"]
                               else "no E_TOO_LONG (want limit:240)")
                    if res["answered"] is not None:
                        verdict += " + EXECUTED (forbidden)"
                ok_all = ok_all and good
                f.write("\n[%d] sent %d B -> %s\n" % (i, target, verdict))
                f.write("    request: %s\n" % line)
                for r in res["replies"]:
                    f.write("    reply @%.3fs: %s\n" % (r["dt"], json.dumps(r["reply"])))
                if res["too_long_line"]:
                    f.write("    console : %s\n" % res["too_long_line"])
                for s in res["other"]:
                    f.write("    other   : %s\n" % s[:160])
                print("%3d B -> %s" % (target, verdict), flush=True)
        finally:
            link.close()
        f.write("\nRESULT: %s\n" % ("PASS" if ok_all else "FAIL"))
    print("RESULT:", "PASS" if ok_all else "FAIL")
    return 0 if ok_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
