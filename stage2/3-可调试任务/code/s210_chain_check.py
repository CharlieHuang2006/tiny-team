#!/usr/bin/env python3
"""s210_chain_check -- S2-10: the card and the Mac's jsonl are the same facts.

    python3 s210_chain_check.py --jsonl ../实操测试数据/S2-10-live.jsonl \
        --dump ../实操测试数据/S2-10-fullcard.dump \
        [--hb ../实操测试数据/S2-10-live-heartbeat.jsonl]

Three questions, answered by comparing field by field instead of trusting a
count:

  1. every jsonl row that has a result is on the card exactly once
     (task, case, run) -> final/va/vb/got_sha identical;
  2. no src=5 record on the card is absent from the jsonl (a record nobody can
     explain is worse than a missing one);
  3. the heartbeats sent during the run are all on the card (Gary's S2-09
     finding 4: the run must not starve the black-box lane).

The dump is a bb_dump capture (`BBD|seq|i|n|b64`) and is reassembled by
bb_verify.load_dump(), i.e. the same code that checks the chain -- one reader.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BB = os.path.join(HERE, "..", "..", "2-黑盒记录", "code")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(BB))

import bb_model      # noqa: E402
import bb_verify     # noqa: E402


def load_jsonl(path):
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def parse_payload(text):
    f = text.split("|")
    if len(f) != 7:
        return None
    return dict(task_id=int(f[0]), case_id=int(f[1]), final=f[2], va=f[3],
                vb=f[4], got_sha=f[5], run=f[6])


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-10 chain vs jsonl")
    ap.add_argument("--jsonl", required=True)
    ap.add_argument("--dump", required=True)
    ap.add_argument("--hb")
    ap.add_argument("--out")
    args = ap.parse_args(argv)

    rows = load_jsonl(args.jsonl)
    raw = bb_verify.load_dump(args.dump)
    recs, why = bb_model.parse_records(raw)
    task_recs = [r for r in recs if r["src"] == bb_model.SRC_TASK]
    chain = {}
    for r in task_recs:
        p = parse_payload(r["payload"].decode("utf-8", "replace"))
        if p is None:
            continue
        # One (task, case, run) can legitimately have more than one record: the
        # RUN_MISMATCH injection reports another result for the same solution,
        # and the dedup key includes the payload exactly so that both can exist.
        chain.setdefault((p["task_id"], p["case_id"], p["run"]), []).append(p)

    matched, field_bad, missing = 0, [], []
    used = {}
    for r in rows:
        if r["final"] is None:
            continue
        key = (r["task_id"], r["case_id"], r["run"])
        want = dict(task_id=r["task_id"], case_id=r["case_id"],
                    final=r["final"], va=r["va"], vb=r["vb"],
                    got_sha=r["got_sha"], run=r["run"])
        cands = chain.get(key)
        if not cands:
            missing.append(list(key))
            continue
        hit = None
        for i, got in enumerate(cands):
            if used.get((key, i)):
                continue
            if all(got[k] == want[k] for k in want):
                hit = i
                break
        if hit is None:
            field_bad.append(dict(key=list(key), want=want,
                                  got=cands[0]))
        else:
            used[(key, hit)] = True
            matched += 1

    extra = []
    for key, cands in chain.items():
        for i, p in enumerate(cands):
            if not used.get((key, i)):
                extra.append(list(key))

    hb = dict(sent=0, on_card=0, missing=[])
    if args.hb:
        sent = [r["payload"] for r in load_jsonl(args.hb)]
        card = set(r["payload"].decode("utf-8", "replace")
                   for r in recs if r["src"] == bb_model.SRC_HEARTBEAT)
        hb["sent"] = len(sent)
        hb["on_card"] = sum(1 for p in sent if p in card)
        hb["missing"] = [p for p in sent if p not in card]

    summary = dict(
        rows=len(rows),
        rows_with_result=sum(1 for r in rows if r["final"] is not None),
        chain_task_records=len(task_recs),
        chain_parsed=sum(len(v) for v in chain.values()),
        matched=matched,
        missing_in_chain=len(missing),
        extra_in_chain=len(extra),
        field_mismatch=len(field_bad),
        heartbeat=hb,
        records=len(recs),
        dump_reason=why,
        samples=dict(missing=missing[:5], extra=extra[:5],
                     field_mismatch=field_bad[:5]),
    )
    text = json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True)
    print(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    ok = (summary["missing_in_chain"] == 0 and summary["extra_in_chain"] == 0
          and summary["field_mismatch"] == 0
          and (not args.hb or hb["sent"] == hb["on_card"]))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
