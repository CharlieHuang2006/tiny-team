#!/usr/bin/env python3
"""s225_report -- S2-25: 374 tasks / 2596 cases on both boards, judged
mechanically from the run's own rows.

    python3 s225_report.py --jsonl ../实操测试数据/S2-25-live.jsonl \
        --out ../实操测试数据/S2-25-report.json

The ticket's acceptance has four mechanical parts, and none of them is a
verdict about a solution:

  1. chain   rows == chain records, seq unique, unlogged 0;
  2. control the 52 reference implementations (29001-29052) all PASS;
  3. board vs model   agreement per row, disagreements listed;
  4. columns  every row carries final/va/vb/got_sha/model_verdict.

One distinction decides whether the first number means anything: a task that
`task_check` refuses never reaches the board, so its rows carry `seq: null`
and `va == vb == REJECTED`.  Those are **not** unlogged (the transport was
never asked) and **not** chain rows (counting them would make the chain look
shorter than the run).  Everything else with a null seq is unlogged, which is
the S2-10 failure mode: the board answered and wrote nothing.

`ABSENT` is task_pair's "-" and means *there were no bytes to hash*.  It is a
value, not a missing column -- L02: a missing thing is not a zero.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import task_pair      # noqa: E402

ABSENT = task_pair.ABSENT
REQUIRED = ("final", "va", "vb", "got_sha", "model_verdict")
CONTROL_LO, CONTROL_HI = 29000, 30000        # 29001..29052 are the controls


def load_jsonl(path):
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def is_check_rejected(row):
    """Refused before packing: three identical REJECTED columns and no seq."""
    return (row.get("final") == "REJECTED" and row.get("va") == "REJECTED"
            and row.get("vb") == "REJECTED" and row.get("seq") is None)


def chain_stats(rows):
    board = [r for r in rows if not is_check_rejected(r)]
    seqs = [r["seq"] for r in board if r.get("seq") is not None]
    unlogged = [r for r in board if r.get("seq") is None]
    seen, dups = {}, []
    for s in seqs:
        seen[s] = seen.get(s, 0) + 1
    dups = sorted(s for s, n in seen.items() if n > 1)
    uniq = sorted(seen)
    gaps = []
    if uniq:
        have = set(uniq)
        gaps = [s for s in range(uniq[0], uniq[-1] + 1) if s not in have]
    return dict(rows=len(rows), board_rows=len(board),
                check_rejected=len(rows) - len(board),
                seq_rows=len(seqs), unique=len(uniq),
                first=(uniq[0] if uniq else None),
                last=(uniq[-1] if uniq else None),
                contiguous=not gaps, gaps=gaps, duplicates=dups,
                unlogged=len(unlogged),
                unlogged_rows=[dict(task_id=r["task_id"], case_id=r["case_id"],
                                    final=r.get("final")) for r in unlogged])


def control_check(rows, lo=CONTROL_LO, hi=CONTROL_HI):
    ctrl = [r for r in rows if lo < r["task_id"] <= hi]
    bad = [dict(task_id=r["task_id"], case_id=r["case_id"],
                final=r.get("final"), expect=r.get("expect"))
           for r in ctrl if r.get("final") != "PASS"]
    return dict(tasks=len({r["task_id"] for r in ctrl}), rows=len(ctrl),
                not_pass=bad)


def board_vs_model(rows):
    """Compared = rows the board actually answered; check-rejected excluded.

    `per_row` covers *every* row (the ticket asks for the comparison row by
    row), with `compared: false` on the ones that never reached a board.
    """
    per_row, dis, sha_dis = [], [], []
    compared = agree = sha_cmp = sha_ok = 0
    for r in rows:
        sent = not is_check_rejected(r)
        same = (r.get("final") == r.get("model_verdict")) if sent else None
        per_row.append(dict(task_id=r["task_id"], case_id=r["case_id"],
                            final=r.get("final"),
                            model_verdict=r.get("model_verdict"),
                            compared=sent, same=same))
        if not sent:
            continue
        compared += 1
        if same:
            agree += 1
        else:
            dis.append(dict(task_id=r["task_id"], case_id=r["case_id"],
                            final=r.get("final"),
                            model_verdict=r.get("model_verdict"),
                            va=r.get("va"), vb=r.get("vb")))
        sha_cmp += 1
        if r.get("got_sha") == r.get("model_got_sha"):
            sha_ok += 1
        else:
            sha_dis.append(dict(task_id=r["task_id"], case_id=r["case_id"],
                                got_sha=r.get("got_sha"),
                                model_got_sha=r.get("model_got_sha"),
                                final=r.get("final"),
                                model_verdict=r.get("model_verdict")))
    return dict(compared=compared, agree=agree, disagree=dis,
                sha_compared=sha_cmp, sha_agree=sha_ok, sha_disagree=sha_dis,
                per_row=per_row)


def missing_fields(rows, required=REQUIRED):
    out = []
    for r in rows:
        miss = [k for k in required if k not in r]
        if miss:
            out.append(dict(task_id=r.get("task_id"),
                            case_id=r.get("case_id"), missing=miss))
    return out


def board_vs_model_csv(rows):
    """One csv line per row: the ticket's "row by row" comparison.

    `sent` says whether the board was asked at all; `same` is blank when it
    was not, because "nobody was asked" is not "they agreed" (L02).
    """
    lines = ["task_id,case_id,final,model_verdict,sent,same"]
    for r in rows:
        sent = not is_check_rejected(r)
        same = ""
        if sent:
            same = "true" if r.get("final") == r.get("model_verdict") \
                else "false"
        lines.append("%s,%s,%s,%s,%s,%s" % (
            r.get("task_id"), r.get("case_id"), r.get("final"),
            r.get("model_verdict"), "true" if sent else "false", same))
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-25 run report")
    ap.add_argument("--jsonl", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--expect-rows", type=int, default=2596,
                    help="the ticket's row count (374 tasks x their cases)")
    ap.add_argument("--csv", default=None,
                    help="write the row-by-row board-vs-model table here")
    args = ap.parse_args(argv)

    rows = load_jsonl(args.jsonl)
    res = dict(jsonl=os.path.abspath(args.jsonl), rows=len(rows),
               expect_rows=args.expect_rows,
               finals=_count(rows, "final"),
               model_finals=_count(rows, "model_verdict"),
               chain=chain_stats(rows),
               control=control_check(rows),
               board_vs_model=board_vs_model(rows),
               missing_fields=missing_fields(rows),
               tasks=len({(r.get("set"), r.get("task_id")) for r in rows}))

    # Structural facts decide the exit code; a control that fails or a board
    # that disagrees with the model is a *result* to hand back, not a broken
    # report -- folding them in here would make the tool judge the solutions.
    structural = dict(
        rows_ok=len(rows) == args.expect_rows,
        seq_unique=not res["chain"]["duplicates"],
        contiguous=res["chain"]["contiguous"],
        unlogged=res["chain"]["unlogged"] == 0,
        columns=not res["missing_fields"])
    res["structural"] = structural
    res["ok"] = all(structural.values())

    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, sort_keys=True, ensure_ascii=False)
    if args.csv:
        with open(args.csv, "w", encoding="utf-8") as f:
            for line in board_vs_model_csv(rows):
                f.write(line + "\n")
    print(json.dumps(dict(rows=res["rows"], tasks=res["tasks"],
                          finals=res["finals"], chain=res["chain"],
                          control=dict(tasks=res["control"]["tasks"],
                                       rows=res["control"]["rows"],
                                       not_pass=len(
                                           res["control"]["not_pass"])),
                          board_vs_model=dict(
                              compared=res["board_vs_model"]["compared"],
                              agree=res["board_vs_model"]["agree"],
                              disagree=len(
                                  res["board_vs_model"]["disagree"]),
                              sha_agree=res["board_vs_model"]["sha_agree"],
                              sha_compared=res["board_vs_model"][
                                  "sha_compared"]),
                          structural=structural, ok=res["ok"]),
                 indent=1, sort_keys=True))
    return 0 if res["ok"] else 1


def _count(rows, key):
    out = {}
    for r in rows:
        v = "none" if r.get(key) is None else str(r.get(key))
        out[v] = out.get(v, 0) + 1
    return out


if __name__ == "__main__":
    raise SystemExit(main())
