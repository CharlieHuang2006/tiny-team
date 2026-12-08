#!/usr/bin/env python3
"""s210_probe_int -- S2-10, Gary's finding 1: 2**62 .. 2**63, three ways.

    python3 s210_probe_int.py --out ../实操测试数据/S2-10-boundary.jsonl

S2-09 delivered a model that was compiled before `sandbox_config.h` gained
LONGLONG, so `2**62*4` overflowed on the Mac and not on the boards: "the one
configuration" was a claim about the header, not about the binaries.  The model
is rebuilt now (S2-10-unix-build.log) and this probe measures what the three
sides actually do, per expression:

    model  task_model.run_case()          (unix port, rebuilt, MPZ on the host)
    A, B   the same case over the wire    (coordinator pairs them -> MTX)

`agree_value` compares the sha256 of the model's repr with the one the
coordinator reports; `agree_verdict` compares the model's verdict with the
paired verdict.  Values inside int64 must agree on all three sides.  Values
outside it are expected to differ (the board is LONGLONG/int64, the host model
is 63-bit small int + MPZ and keeps going); that difference is *recorded* here
and written into 框架.md §8 rather than hidden behind a smaller probe range.
"""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import s210_live as L          # noqa: E402
import task_model              # noqa: E402
import task_pack               # noqa: E402

TID = 92
# (label, expression, inside_int64)
PROBES = [
    ("2^62-1", "2**62 - 1", True),
    ("2^62", "2**62", True),
    ("-2^62", "-(2**62)", True),
    ("2^63-1", "2**63 - 1", True),
    ("-2^63", "-(2**63)", True),
    ("2^63", "2**63", False),
    ("2^62*4", "2**62 * 4", False),
    ("2^100", "2**100", False),
]


def model_row(src, cid):
    row = task_model.run_case(src, "f", [], 0, cid, 2.0)
    got = row.get("got_repr")
    sha = None if got is None else hashlib.sha256(got.encode("utf-8")).hexdigest()
    return row, sha


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-10 int boundary probe")
    ap.add_argument("--out", default=os.path.join(HERE, "..", "实操测试数据",
                                                  "S2-10-boundary.jsonl"))
    args = ap.parse_args(argv)
    if not task_model.available():
        print("model missing: %s" % task_model.model_path(), file=sys.stderr)
        return 2

    link = L.Link(L.COORD)
    runner = L.Runner(link, {}, verbose=False)
    rows = []
    try:
        link.drain(0.5)
        if not runner.select_target("X"):
            raise SystemExit("coordinator did not answer MTT|X")
        cases = [dict(case_id=i, args=[], expect=0)
                 for i in range(len(PROBES))]
        for i, (label, expr, inside) in enumerate(PROBES):
            src = "def f():\n    return %s\n" % expr
            # One task id per expression: the board keeps one source per task id,
            # and re-sending the same id with a different source is not a thing
            # the wire supports (S2-10: it left both boards silent).
            tid = TID + i
            task = dict(task_id=tid, entry="f", src=src, cases=[cases[i]])
            task["cases"][0]["case_id"] = 0
            cases[i]["case_id"] = 0
            mrow, msha = model_row(src, i)
            src_frames, case_frames = L.split_frames(task_pack.pack_task(task))
            for f in src_frames:
                link.send(f)
            for f in case_frames[0][1]:
                link.send(f)
            mtx = runner.wait_mtx(tid, 0)
            board_sha = None if mtx is None else mtx["got_sha"]
            rows.append(dict(
                label=label, expr=expr, inside_int64=inside,
                model_verdict=mrow.get("verdict"),
                model_repr=mrow.get("got_repr"),
                model_sha=msha,
                final=None if mtx is None else mtx["final"],
                va=None if mtx is None else mtx["va"],
                vb=None if mtx is None else mtx["vb"],
                board_sha=board_sha,
                agree_value=(msha is not None and msha == board_sha),
                agree_verdict=(mtx is not None and
                               mrow.get("verdict") == mtx["final"]),
            ))
            print("%-8s %-12s model=%-10s board=%-10s value=%s" % (
                label, expr, mrow.get("verdict"), None if mtx is None
                else mtx["final"], "same" if rows[-1]["agree_value"]
                else "different"), flush=True)
    finally:
        link.close()

    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    inside = [r for r in rows if r["inside_int64"]]
    outside = [r for r in rows if not r["inside_int64"]]
    summary = dict(
        probes=len(rows),
        inside_int64=len(inside),
        inside_agree=sum(1 for r in inside if r["agree_value"] and
                         r["agree_verdict"]),
        outside_int64=len(outside),
        outside_agree=sum(1 for r in outside if r["agree_value"] and
                          r["agree_verdict"]),
        jsonl=os.path.abspath(args.out),
    )
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0 if summary["inside_agree"] == summary["inside_int64"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
