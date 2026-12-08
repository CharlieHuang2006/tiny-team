#!/usr/bin/env python3
"""s216_depth -- the board's payload parse-tree depth, per (task, case).

    python3 s216_depth.py --set-dir ../实操测试数据/S2-12/v3 \
                          --set-dir ../实操测试数据/S2-17/v3 \
                          --set-dir ../实操测试数据/S2-19/v3

S2-14 proved from the wire that the board refuses a payload at `S3 tree
check` while the model says PASS, and the 528 live rows line up with one
number: the parse-tree depth of `repr((tuple(args), expect))`.

`tree_ok()` (edge/bench/s2_mpy_embed/s2_task.c:296) walks the parse tree of
the payload.  `py/grammar.h` gives each bracket its own node and puts a
`testlist_comp` node around two or more items, and `eval_input` is the root,
so the depth we count here is:

    eval_input                          +1
    each list/tuple bracket             +1
    a list with >= 2 items              +1   (testlist_comp)
    a non-empty tuple                   +1   (testlist_comp)
    a scalar                            +1

This is the *unfolded* worst case.  MicroPython also folds constant tuples
into one `const_object`, which only ever makes a payload shallower, so a case
under the line here is under it on the board too.

`--check` replays S2-14's rows (task files + live jsonl) and refuses to print
anything if the rule disagrees with the board even once.  This is a model of
the board, not the board: the verdict that counts is S2-16-live.jsonl.

S2-20 raised the board's constant from 8 to 11, so `LIMIT` now models the new
firmware and `OLD_LIMIT` (8) keeps S2-14's 528 rows as the historical
calibration: with 8 the rule must reproduce "depth 7 accepted, 8 refused" on
every row; with 11 none of those rows may be predicted refused.  The new value
is derived in `s220_boundary.py --calc` (deepest legal payload = 10).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import s214_run     # noqa: E402  (load_set / set_name_for, both already tested)

DATA = os.path.join(HERE, "..", "实操测试数据")
LIMIT = 11          # S2-20: the board's S2_TREE_DEPTH; see s220_boundary.py --calc
OLD_LIMIT = 8       # S2-14's firmware, kept as the historical calibration


def mp_depth(value):
    """MicroPython parse-tree depth of one literal value (see the module doc)."""
    if isinstance(value, list):
        extra = 1 if len(value) >= 2 else 0
        return 1 + extra + max([mp_depth(x) for x in value] or [0])
    if isinstance(value, tuple):
        if not value:
            return 1
        return 2 + max(mp_depth(x) for x in value)
    return 1


def payload_depth(args, expect):
    """Depth of `repr((tuple(args), expect))`, eval_input included."""
    return 1 + max(mp_depth(tuple(args)), mp_depth(expect))


def case_depth(case):
    return payload_depth(case["args"], case["expect"])


def will_reject(args, expect, limit=None):
    """True when the board's `tree_ok` is expected to refuse this payload."""
    return payload_depth(args, expect) >= (LIMIT if limit is None else limit)


def task_depths(task, limit=None):
    """-> [(case_id, depth, will_reject), ...] in case order."""
    return [(c["case_id"], case_depth(c),
             will_reject(c["args"], c["expect"], limit))
            for c in task["cases"]]


def load_rows(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def report(set_dirs, rows_path=None, limit=None):
    """-> dict with per-set/per-task depth and any prediction disagreements."""
    limit = LIMIT if limit is None else limit
    out = dict(limit=limit, old_limit=OLD_LIMIT, sets={}, rows=None)
    by_key = {}
    for path in set_dirs:
        set_name = s214_run.set_name_for(path)
        tasks, problems = s214_run.load_set(path)
        if problems:
            raise SystemExit("task files are not loadable: %r" % (problems,))
        entry = dict(tasks={}, cases=0, max=0, at_or_over=[], problems=[])
        for task in tasks:
            depths = task_depths(task, limit)
            entry["tasks"][str(task["task_id"])] = depths
            entry["cases"] += len(depths)
            for cid, depth, over in depths:
                entry["max"] = max(entry["max"], depth)
                by_key[(set_name, task["task_id"], cid)] = (depth, over)
                if over:
                    entry["at_or_over"].append([task["task_id"], cid, depth])
        out["sets"][set_name] = entry
    if rows_path:
        rows = load_rows(rows_path)
        miss = []
        for row in rows:
            key = (row["set"], row["task_id"], row["case_id"])
            depth, over = by_key[key]
            board_rejected = row["final"] == "REJECTED"
            if over != board_rejected:
                miss.append(dict(set=row["set"], task_id=row["task_id"],
                                 case_id=row["case_id"], final=row["final"],
                                 depth=depth, predicted="REJECTED" if over
                                 else "not REJECTED"))
        out["rows"] = dict(rows=len(rows), disagreements=miss)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="board payload tree depth")
    ap.add_argument("--set-dir", action="append", required=True)
    ap.add_argument("--rows", default=None,
                    help="a live jsonl (S2-16/S2-20) to compare the prediction "
                         "with; replaying S2-14's rows needs --limit 8, because "
                         "they were produced by the 8 firmware")
    ap.add_argument("--json", default=None, help="write the full table here")
    ap.add_argument("--limit", type=int, default=None,
                    help="S2_TREE_DEPTH to model (default %d; S2-14 was %d)"
                         % (LIMIT, OLD_LIMIT))
    args = ap.parse_args(argv)

    res = report(args.set_dir, args.rows, args.limit)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, sort_keys=True)
    for name in sorted(res["sets"]):
        entry = res["sets"][name]
        print("%s: %d cases, max depth %d, at/over %d: %d"
              % (name, entry["cases"], entry["max"], res["limit"],
                 len(entry["at_or_over"])))
    if res["rows"]:
        print("rows %d, prediction disagreements %d"
              % (res["rows"]["rows"], len(res["rows"]["disagreements"])))
        for d in res["rows"]["disagreements"]:
            print("  %(set)s %(task_id)s/%(case_id)s final=%(final)s depth=%(depth)d"
                  % d)
        if res["rows"]["disagreements"]:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
