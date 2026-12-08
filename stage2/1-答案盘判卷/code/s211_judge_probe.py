#!/usr/bin/env python3
"""s211_judge_probe -- S2-11 item 1: where does the reference solution stop PASSing?

    python3 s211_judge_probe.py --out ../实操测试数据/S2-11-judgeprobe.jsonl

S2-10 judged task 1 / case 0 (the reference solution, got_sha 06e9d52c...) and
both boards answered FAIL, while the same sha was a PASS in S2-07 on 5d5eb7e.
`jl_verdict()` can only answer FAIL when `jl_lookup()` found an entry AND the
stored sha differs (a missing entry is UNKNOWN, judge_lib.c:179-191), so the
first question is not "what is the verdict" but "what is on the card and in
the boards' index".

This probe records the three facts that separate those cases, in one run:

  1. what each board says its index is (`ASL|` -> digest, count, bytes),
  2. what B can read back from the card (`ASV|` -> digest, count, bytes),
  3. what the boards answer for task 1 / case 0, ref and both wrong solutions,
     with the raw line kept.

The expected values come from the bank file the Mac sends, so the row carries
`bank_sha256` and `expected_sha` next to the board's answer: a row that says
FAIL with expected_sha == got_sha is a contradiction, not a verdict.
"""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import judge_model as J          # noqa: E402
import judge_serial as S         # noqa: E402
from bank import tasks as bank   # noqa: E402

TID = 1
CID = 0


def run_solution(task_id, solution, data):
    import subprocess

    path = os.path.join(HERE, "..", "实操测试数据", "_s211_case.txt")
    with open(path, "wb") as f:
        f.write(data)
    cp = subprocess.run(
        [sys.executable, os.path.join(HERE, "bank", "run_solution.py"),
         "--task", str(task_id), "--solution", solution, "--input", path],
        capture_output=True, timeout=5.0)
    if cp.returncode != 0:
        raise RuntimeError(cp.stderr.decode()[:200])
    return cp.stdout


def bank_entry(lib, task, case):
    """The (norm, expected sha) the card is supposed to hold for one row."""
    e = J.lookup(lib, task, case)
    if e is None:
        return 0, None
    return e["norm"], e["sha"]


def parse_asl(line):
    """ASL|unit|ready|count|digest  (the third field is *ready*)."""
    f = (line or "").split("|")
    if len(f) < 5 or f[0] != "ASL":
        return None
    try:
        return dict(unit=f[1], ready=int(f[2]), count=int(f[3]), digest=f[4])
    except ValueError:
        return None


def parse_asv(line, extras):
    for ln in [line] + list(extras):
        if ln is None or not ln.startswith("ASV|"):
            continue
        f = ln.split("|")
        if len(f) < 5:
            continue
        return dict(unit=f[1], count=int(f[2]), bytes=int(f[3]), digest=f[4])
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-11 judge regression probe")
    ap.add_argument("--out", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-11-judgeprobe.jsonl"))
    ap.add_argument("--port", default=S.PORTS["coord"])
    ap.add_argument("--req0", type=int, default=6200)
    args = ap.parse_args(argv)

    lib = open(os.path.join(HERE, "..", "实操测试数据", "S2-04-bank",
                            "ans.bin"), "rb").read()
    bank_sha = hashlib.sha256(lib).hexdigest()
    norm, want = bank_entry(lib, TID, CID)
    case_in = bank.CASES[TID]["cases"][CID].encode("utf-8")
    rows = []
    req = args.req0

    with S.Link(args.port) as link:
        link.drain(0.5)
        st = S.status(link)
        asv_line, extras = S.readback(link)
        for line in st:
            rec = parse_asl(line)
            if rec is None:
                continue
            rec.update(kind="asl", bank_sha256=bank_sha)
            rows.append(rec)
            print("ASL", json.dumps(rec, sort_keys=True))
        rec = parse_asv(asv_line, extras)
        if rec is not None:
            rec.update(kind="asv", bank_sha256=bank_sha)
            rows.append(rec)
            print("ASV", json.dumps(rec, sort_keys=True))

        for sol in ("ref", "wrong0", "wrong1"):
            sub = run_solution(TID, sol, case_in)
            sub_sha = hashlib.sha256(J.normalize(norm, sub)).hexdigest()
            reply, receipt, t_rep, t_rec, extras = S.judge_once_bb(
                link, req, TID, CID, sub)
            row = dict(req=req, task=TID, case=CID, solution=sol,
                       bank_sha256=bank_sha, norm_kind=norm,
                       submission_sha=sub_sha,
                       bank_expected_sha=want.hex() if want else None,
                       raw=[ln for ln in extras if ln.startswith(("ASR|",
                                                                  "ASM|",
                                                                  "ASE|"))],
                       reply_t=None if reply is None else reply["t"],
                       reply_verdict=(None if reply is None
                                      else reply.get("verdict")),
                       reply_sha=(None if reply is None or not reply.get("got_sha")
                                  else reply["got_sha"].hex()),
                       bb_seq=None if receipt is None else receipt["seq"])
            rows.append(row)
            print(json.dumps(row, sort_keys=True))
            req += 1

    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
