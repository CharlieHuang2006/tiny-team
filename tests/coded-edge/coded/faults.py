#!/usr/bin/env python3
"""T-03 abnormal-path driver, using the firmware's own fault injection.

    协议.md §故障注入:  f=1 value flipped, checksum left on the old value
                      f=2 value flipped, checksum recomputed ("self-consistent
                          wrong answer" - only cross-shard agreement catches it)
                      d=1 compute nothing, stay silent (dead board)
                      y=ms sleep first, then answer (straggler)

Nothing here corrupts data on the Mac side: the boards are asked to misbehave,
so what we measure is what the real system does.

    python3 coded/faults.py --runs 3 --out ../raw/T-03-faults.jsonl \
        --summary ../raw/T-03-faults-summary.json
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import codec  # noqa: E402
import dispatch  # noqa: E402
import tasks  # noqa: E402


def mv_case(link, args, rec, run, case, task, encoding, n, k, send, inject=None,
            arrivals=None, early=None, expect="decode", drain=0.0):
    """One mv scenario.  `arrivals` is how many distinct shards we expect back;
    `early` is how many we stop at (default: all expected)."""
    gen = codec.generator(encoding, n, k)
    shards = codec.encode_rows(task["blocks"], gen)
    w = task["block_rows"]
    inject = inject or {}
    arrivals = sorted(send) if arrivals is None else sorted(arrivals)
    ids = dict((s, args.id_base + 100 * run + s) for s in range(n))
    t0 = time.monotonic()
    sent_at, req_lines = {}, {}
    for s in send:
        req_lines[s] = tasks.mv_request(ids[s], s, shards[s], task["x"],
                                        inject=inject.get(s))
        sent_at[s] = link.send(req_lines[s])
        time.sleep(args.gap)
    stop_at = len(arrivals) if early is None else early
    col = dispatch.collect(link, ids, w, t0, args.timeout, stop_at,
                           rec, run, case, req_lines, sent_at)
    row = {
        "case": case, "encoding": encoding, "n": n, "k": k, "seed": task["seed"],
        "vec_len": task["vec_len"], "block_rows": w, "sent": sorted(send),
        "injected": dict((str(s), i) for s, i in sorted(inject.items())),
        "expected_arrivals": arrivals, "arrived": sorted(col["got"]),
        "copies": dict((str(s), c) for s, c in sorted(col["copies"].items())),
        "physical_copies": sum(col["copies"].values()),
        "rejected": len(col["rejected"]), "stale": len(col["stale"]),
        "expect": expect,
        "t_s": round(time.monotonic() - t0, 3),
    }
    if len(col["got"]) < k:
        row["observed"] = "refused: %d of %d shards arrived, need %d" % (
            len(col["got"]), n, k)
        row["ok"] = expect == "refuse"
    else:
        vals = dict((s, dispatch.cells_from_hex(col["got"][s], w)) for s in col["got"])
        try:
            blocks, checks = codec.decode_consistent(gen, vals, k, w)
        except codec.InconsistentShards as exc:
            row["observed"] = "refused: %s" % exc
            row["crosschecks"] = 0
            row["ok"] = expect == "refuse"
        else:
            chk = tasks.check_mv(blocks, task)
            row["observed"] = "decoded"
            row["crosschecks"] = checks
            row["matches_truth"] = chk["ok"]
            row["first_diff"] = chk["first_diff"]
            if expect == "decode":
                row["ok"] = chk["ok"]
            elif expect == "false_accept":
                row["ok"] = not chk["ok"]
            else:
                row["ok"] = False
    row["early_t_s"] = (round(sorted(col["arrivals"].values())[stop_at - 1] - t0, 3)
                        if len(col["times"]) >= stop_at else None)
    if drain:
        # keep listening after the answer is already usable, so the injected
        # replies that must NOT be counted get a chance to show up
        late = dispatch.collect(link, ids, w, t0, time.monotonic() - t0 + drain, 99,
                                rec, run, case, req_lines, sent_at)
        row["rejected"] += len(late["rejected"])
        row["late_replies"] = sum(late["copies"].values())
        row["late_rejects"] = [r["why"] for r in late["rejected"]]
    rec.write(dict(row, tag=case, kind="case"))
    print(json.dumps(dict((k2, row[k2]) for k2 in ("case", "expect", "observed",
                                                   "arrived", "rejected", "t_s", "ok")),
                     sort_keys=True), flush=True)
    return row


def crc_case(link, args, rec, run, case, task, n, inject=None, arrivals=None,
             expect="ok"):
    inject = inject or {}
    arrivals = list(range(n)) if arrivals is None else sorted(arrivals)
    ids = dict((s, args.id_base + 100 * run + s) for s in range(n))
    t0 = time.monotonic()
    sent_at, req_lines = {}, {}
    for s in range(n):
        req_lines[s] = tasks.crc_request(ids[s], s, task["payload"],
                                         inject=inject.get(s))
        sent_at[s] = link.send(req_lines[s])
        time.sleep(args.gap)
    col = dispatch.collect(link, ids, 2, t0, args.timeout, len(arrivals),
                           rec, run, case, req_lines, sent_at)
    row = {"case": case, "encoding": "repeat", "n": n, "k": 1, "seed": task["seed"],
           "sent": list(range(n)), "expected_arrivals": arrivals,
           "injected": dict((str(s), i) for s, i in sorted(inject.items())),
           "arrived": sorted(col["got"]),
           "copies": dict((str(s), c) for s, c in sorted(col["copies"].items())),
           "physical_copies": sum(col["copies"].values()),
           "rejected": len(col["rejected"]), "stale": len(col["stale"]),
        "expect": expect,
           "t_s": round(time.monotonic() - t0, 3)}
    try:
        got = codec.repetition_decode([col["got"][s] for s in sorted(col["got"])])
    except codec.CopyMismatch as exc:
        row["observed"] = "refused: %s" % exc
        row["ok"] = expect == "refuse"
    except codec.NotEnoughShards as exc:
        row["observed"] = "refused: %s" % exc
        row["ok"] = expect == "refuse"
    else:
        chk = tasks.check_crc(got, task)
        row["observed"] = "decoded"
        row["matches_truth"] = chk["ok"]
        row["first_diff"] = chk["first_diff"]
        row["ok"] = ((expect == "ok" and chk["ok"])
                     or (expect == "false_accept" and not chk["ok"]))
    rec.write(dict(row, tag=case, kind="case"))
    print(json.dumps(dict((k2, row[k2]) for k2 in ("case", "expect", "observed",
                                                   "arrived", "rejected", "t_s", "ok")),
                     sort_keys=True), flush=True)
    return row


CASES = [
    # name, encoding, n, k, send, inject, arrivals, early, expect
    ("drop-one-of-parity", "parity", 3, 2, [0, 1], {}, None, None, "decode"),
    ("drop-two-of-four", "vandermonde", 4, 2, [0, 3], {}, None, None, "decode"),
    ("drop-too-many", "vandermonde", 4, 2, [1], {}, None, None, "refuse"),
    ("silent-copies-d1", "parity", 3, 2, [0, 1, 2], {2: {"d": 1}}, [0, 1], None,
     "decode"),
    ("bad-checksum-f1", "parity", 3, 2, [0, 1, 2], {2: {"f": 1}}, [0, 1], None,
     "decode"),
    ("self-consistent-wrong-f2-spare", "parity", 3, 2, [0, 1, 2], {2: {"f": 2}},
     None, None, "refuse"),
    ("self-consistent-wrong-f2-minimum", "parity", 3, 2, [0, 2], {2: {"f": 2}},
     None, None, "false_accept"),
    ("straggler-y1500", "parity", 3, 2, [0, 1, 2], {2: {"y": 1500}}, None, 2,
     "decode"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3, help="repeat the matrix this often")
    ap.add_argument("--vec-len", type=int, default=4)
    ap.add_argument("--block-rows", type=int, default=0)
    ap.add_argument("--crc-len", type=int, default=16)
    ap.add_argument("--seed", type=int, default=20261128)
    ap.add_argument("--timeout", type=float, default=45.0)
    ap.add_argument("--gap", type=float, default=0.3)
    ap.add_argument("--boot", type=float, default=20.0)
    ap.add_argument("--id-base", type=int, default=7000)
    ap.add_argument("--port", default=dispatch.HOST_PORT)
    ap.add_argument("--out", required=True)
    ap.add_argument("--summary", default=None)
    args = ap.parse_args()
    if args.block_rows == 0:
        args.block_rows = tasks.max_block_rows(args.vec_len)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    rows = []
    link = dispatch.Link(args.port)
    try:
        print("booting: draining %gs" % args.boot, flush=True)
        link.pump(time.monotonic() + args.boot)
        rec = dispatch.Recorder(args.out)
        for i in range(args.runs):
            seed = args.seed + i
            for j, (name, enc, n, k, send, inject, arrivals, early,
                    expect) in enumerate(CASES):
                task = tasks.make_mv(seed + j, args.vec_len, k, args.block_rows)
                drain = 1.5 if any(v.get("f") == 1 or v.get("d") == 1
                                   for v in inject.values()) else 0.0
                rows.append(mv_case(link, args, rec, 100 * i + j, name, task, enc, n, k,
                                    send, inject, arrivals, early, expect, drain))
            rows.append(crc_case(link, args, rec, 100 * i + 50, "repeat-agree",
                                 tasks.make_crc(seed, args.crc_len), 3, expect="ok"))
            rows.append(crc_case(link, args, rec, 100 * i + 51, "repeat-f2-disagree",
                                 tasks.make_crc(seed + 1, args.crc_len), 3,
                                 {1: {"f": 2}, 2: {"f": 2}}, expect="refuse"))
            rows.append(crc_case(link, args, rec, 100 * i + 52, "repeat-d1-silent",
                                 tasks.make_crc(seed + 2, args.crc_len), 3,
                                 {1: {"d": 1}, 2: {"d": 1}}, [0], expect="ok"))
        rec.close()
    finally:
        link.close()

    by_case = {}
    for r in rows:
        by_case.setdefault(r["case"], []).append(bool(r["ok"]))
    summary = {"runs": args.runs, "all_expected": all(r["ok"] for r in rows),
               "cases": dict((c, {"ok": sum(v), "n": len(v)})
                             for c, v in sorted(by_case.items()))}
    print(json.dumps(summary, indent=1, sort_keys=True))
    if args.summary:
        with open(args.summary, "w", encoding="utf-8") as f:
            json.dump({"summary": summary, "cases": rows}, f, indent=1, sort_keys=True)


if __name__ == "__main__":
    main()
