#!/usr/bin/env python3
"""s229_report -- S2-29: 321 tasks / 2228 cases, dry and live, from the rows.

    python3 s229_report.py --dry ../实操测试数据/S2-29-dry.jsonl \
        --live ../实操测试数据/S2-29-live.jsonl \
        --out ../实操测试数据/S2-29-report.json \
        --csv ../实操测试数据/S2-29-board-vs-model.csv

The four questions S2-25 already answers are answered by `s225_report` -- this
script does not keep a second opinion about the chain, the 52 controls, board
vs model or the required columns.  What S2-29 adds is the fifth one: **dry vs
live, row by row** -- which rows changed verdict once the boards ran them, and
which rows exist on only one side.

A row in the dry file with no live counterpart is a finding, not "unchanged"
(L02: a missing thing is not a value).  It is listed with `why`, and `matched`
counts only the keys both sides have.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import s225_report as R          # noqa: E402

DEFAULT_ROWS = 2228              # 321 tasks x their own v2 cases (ticket)


def index_rows(rows):
    """-> ({key: row}, [keys seen twice]); key = (set, task_id, case_id)."""
    idx, dups = {}, []
    for r in rows:
        key = (r.get("set"), r.get("task_id"), r.get("case_id"))
        if key in idx:
            dups.append(key)
        idx[key] = r
    return idx, sorted(dups, key=lambda k: (str(k[0]), k[1] or 0, k[2] or 0))


def dry_vs_live(dry_rows, live_rows):
    """Every row either matched on `final`, or is in `diffs` with a reason."""
    dr, ddup = index_rows(dry_rows)
    lr, ldup = index_rows(live_rows)
    diffs = []
    keys = sorted(set(dr) | set(lr), key=lambda k: (str(k[0]), k[1] or 0,
                                                    k[2] or 0))
    for key in keys:
        d, l = dr.get(key), lr.get(key)
        base = dict(set=key[0], task_id=key[1], case_id=key[2])
        if d is None:
            diffs.append(dict(base, dry=None, live=l.get("final"),
                              why="only in live"))
        elif l is None:
            diffs.append(dict(base, dry=d.get("final"), live=None,
                              why="only in dry"))
        elif d.get("final") != l.get("final"):
            diffs.append(dict(base, dry=d.get("final"), live=l.get("final"),
                              dry_model=d.get("model_verdict"),
                              live_model=l.get("model_verdict"),
                              seq=l.get("seq"), why="final differs"))
    return dict(dry_rows=len(dry_rows), live_rows=len(live_rows),
                matched=len(set(dr) & set(lr)),
                duplicate_keys=ddup + ldup, diffs=diffs)


def build_report(dry_rows, live_rows, expect_rows=DEFAULT_ROWS):
    res = dict(rows=len(live_rows), expect_rows=expect_rows,
               tasks=len({(r.get("set"), r.get("task_id")) for r in live_rows}),
               finals=R._count(live_rows, "final"),
               model_finals=R._count(live_rows, "model_verdict"),
               chain=R.chain_stats(live_rows),
               control=R.control_check(live_rows),
               board_vs_model=R.board_vs_model(live_rows),
               missing_fields=R.missing_fields(live_rows),
               dry_vs_live=dry_vs_live(dry_rows, live_rows))
    structural = dict(
        rows_ok=len(live_rows) == expect_rows,
        seq_unique=not res["chain"]["duplicates"],
        contiguous=res["chain"]["contiguous"],
        unlogged=res["chain"]["unlogged"] == 0,
        columns=not res["missing_fields"])
    res["structural"] = structural
    res["ok"] = all(structural.values())
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-29 dry/live run report")
    ap.add_argument("--dry", required=True)
    ap.add_argument("--live", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--csv", default=None,
                    help="row-by-row board-vs-model table (S2-25's shape)")
    ap.add_argument("--expect-rows", type=int, default=DEFAULT_ROWS)
    args = ap.parse_args(argv)

    dry_rows = R.load_jsonl(args.dry)
    live_rows = R.load_jsonl(args.live)
    res = build_report(dry_rows, live_rows, args.expect_rows)
    res["dry_jsonl"] = os.path.abspath(args.dry)
    res["live_jsonl"] = os.path.abspath(args.live)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, sort_keys=True, ensure_ascii=False)
    if args.csv:
        with open(args.csv, "w", encoding="utf-8") as f:
            for line in R.board_vs_model_csv(live_rows):
                f.write(line + "\n")
    bvm = res["board_vs_model"]
    print(json.dumps(dict(rows=res["rows"], tasks=res["tasks"],
                          finals=res["finals"], chain=res["chain"],
                          control=dict(tasks=res["control"]["tasks"],
                                       rows=res["control"]["rows"],
                                       not_pass=len(res["control"]["not_pass"])),
                          board_vs_model=dict(compared=bvm["compared"],
                                              agree=bvm["agree"],
                                              disagree=len(bvm["disagree"]),
                                              sha_agree=bvm["sha_agree"],
                                              sha_compared=bvm["sha_compared"]),
                          dry_vs_live=dict(matched=res["dry_vs_live"]["matched"],
                                           diffs=len(res["dry_vs_live"]["diffs"]),
                                           duplicate_keys=len(
                                               res["dry_vs_live"]["duplicate_keys"])),
                          structural=res["structural"], ok=res["ok"]),
                     indent=1, sort_keys=True))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
