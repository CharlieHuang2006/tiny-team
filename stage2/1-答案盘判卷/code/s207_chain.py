"""s207_chain -- all 150 bank submissions, judged on the boards, each final
judgement recorded on the card, and every label proved against the record.

    python3 s207_chain.py --out ../实操测试数据/S2-07-chain.jsonl

Two phases, one serial port:
  1. live: send every submission, keep the paired reply AND the card's receipt
     (`ASFR|<req>|<seq>`), timing the two hops apart;
  2. chain: close the judge link, read the records the run created with the
     S2-06 tools, and compare them with the labels field by field.

A row whose receipt never came is written `bb_seq: null, unlogged: true`; it is
never given a number it did not receive (L02).
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import judge_model as J          # noqa: E402
import judge_serial as S         # noqa: E402
import s207_lib as L             # noqa: E402
import s211_bank_guard as G      # noqa: E402
from bank import tasks as bank   # noqa: E402

TIMEOUT = 5.0


def truth_normalise(kind, data):
    """Independent implementation -- see judge_model's docstring."""
    if kind == "exact":
        return data
    out = []
    for line in data.split(b"\n"):
        out.append(line.rstrip(b" \t\r"))
    while out and out[-1] == b"":
        out.pop()
    return b"\n".join(out)


def run_solution(task_id, solution, data, workdir):
    path = os.path.join(workdir, "_case.txt")
    with open(path, "wb") as f:
        f.write(data)
    cp = subprocess.run(
        [sys.executable, os.path.join(HERE, "bank", "run_solution.py"),
         "--task", str(task_id), "--solution", solution, "--input", path],
        capture_output=True, timeout=TIMEOUT)
    if cp.returncode != 0:
        raise RuntimeError(cp.stderr.decode()[:200])
    return cp.stdout


def status_seq(link, timeout=5.0):
    """BBQ|0|0 -> BBS|<next seq>|...: where the chain has got to."""
    link.send("BBQ|0|0")
    deadline = time.time() + timeout
    while time.time() < deadline:
        line = link.readline(0.3)
        if line and line.startswith("BBS|"):
            try:
                return int(line.split("|")[1])
            except (ValueError, IndexError):
                return None
    return None


def compare_with(rows, path):
    """Row-by-row against an earlier run (S2-07's 150 rows by default).

    Compares the three fields a verdict is made of; `bb_seq` is deliberately
    not compared -- the card keeps growing, so the same judgement gets a
    different seq on a later run, and pretending otherwise would fail a run
    that is correct.
    """
    old = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            old[(r["task"], r["case"], r["solution"])] = r
    same = diff = missing = 0
    details = []
    for r in rows:
        k = (r["task"], r["case"], r["solution"])
        o = old.get(k)
        if o is None:
            missing += 1
            details.append("missing %s" % (k,))
            continue
        fields = [f for f in ("verdict", "got_sha", "truth")
                  if r.get(f) != o.get(f)]
        if fields:
            diff += 1
            details.append("%s %s now=%s old=%s"
                           % (k, ",".join(fields),
                              [r.get(f) for f in fields],
                              [o.get(f) for f in fields]))
        else:
            same += 1
    return dict(compared=len(rows), same=same, different=diff,
                missing=missing, against=os.path.basename(path),
                details=details[:20])


def median(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def p95(xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-04-bank"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", default=S.PORTS["coord"])
    ap.add_argument("--req0", type=int, default=6000)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--compare", default=None,
                    help="jsonl of an earlier run (e.g. S2-07-chain.jsonl)")
    args = ap.parse_args(argv)

    lib = open(os.path.join(args.bank, "ans.bin"), "rb").read()
    bank_sha = hashlib.sha256(lib).hexdigest()

    rows = []
    counts = dict(PASS=0, FAIL=0, UNKNOWN=0, ERROR=0, JUDGE_MISMATCH=0)
    false_pass = 0
    truth_mismatch = 0
    sha_mismatch = 0
    missed = 0
    unlogged = 0
    req = args.req0
    started = time.time()

    with S.Link(args.port) as link:
        link.drain(0.5)
        # S2-11 item 1: the library is mutable state on a shared card -- the
        # 25-vector replay leaves its own one-entry library behind, and S2-10
        # then judged the reference solution against it (FAIL was correct about
        # the wrong library).  Prove the bank before judging anything.
        try:
            bankguard = G.ensure_bank(link, lib)
        except G.BankError as exc:
            print("BANK NOT READY, refusing to judge:", exc)
            return 2
        print("bank:", json.dumps(bankguard, sort_keys=True))
        seq0 = status_seq(link)
        print("chain next seq before the run:", seq0)
        for tid in sorted(bank.CASES):
            t = bank.CASES[tid]
            for ci, case_in in enumerate(t["cases"]):
                expected = run_solution(tid, "ref", case_in.encode("utf-8"),
                                        args.bank)
                for sol in ("ref", "wrong0", "wrong1"):
                    sub = run_solution(tid, sol, case_in.encode("utf-8"),
                                       args.bank)
                    reply, receipt, t_rep, t_rec, _ex = S.judge_once_bb(
                        link, req, tid, ci, sub)
                    truth = ("PASS" if truth_normalise(t["norm"], sub) ==
                             truth_normalise(t["norm"], expected) else "FAIL")
                    want_sha = hashlib.sha256(
                        truth_normalise(t["norm"], sub)).digest()
                    if reply is None:
                        verdict, got_sha, text, judge = "LOST", b"", "", ""
                        missed += 1
                    else:
                        if reply["t"] == "ASR":
                            text = "ASR|%d|%d|%d|%s|%s|%s" % (
                                reply["req"], reply["task"], reply["case"],
                                reply["verdict"], reply["got_sha"].hex(),
                                reply["judge"])
                            judge = reply["judge"]
                        else:
                            text = "ASM|%d|%d|%d|%s|%s|%s" % (
                                reply["req"], reply["task"], reply["case"],
                                reply["a"], reply["b"],
                                reply["got_sha"].hex())
                            judge = ""
                        verdict = (reply["verdict"] if reply["t"] == "ASR"
                                   else J.VERDICT_MISMATCH)
                        got_sha = reply["got_sha"]
                    sha_ok = (got_sha == want_sha) and bool(got_sha)
                    if not sha_ok and reply is not None:
                        sha_mismatch += 1
                    if verdict == "PASS" and truth == "FAIL":
                        false_pass += 1
                    if verdict in ("PASS", "FAIL") and verdict != truth:
                        truth_mismatch += 1
                    counts[verdict if verdict in counts else "ERROR"] += 1
                    bb_seq = receipt["seq"] if receipt else None
                    if bb_seq is None:
                        unlogged += 1
                    rows.append(dict(
                        req=req, task=tid, case=ci, solution=sol,
                        norm=t["norm"], verdict=verdict, truth=truth,
                        got_sha=got_sha.hex(), sha_ok=sha_ok, judge=judge,
                        bb_seq=bb_seq, unlogged=bb_seq is None,
                        t_reply_ms=None if t_rep is None else round(t_rep * 1000),
                        t_receipt_ms=None if t_rec is None else round(t_rec * 1000),
                        reply=text))
                    req += 1
                    if args.limit and len(rows) >= args.limit:
                        break
                if args.limit and len(rows) >= args.limit:
                    break
            if args.limit and len(rows) >= args.limit:
                break
        seq1 = status_seq(link)
        elapsed = time.time() - started
        print("chain next seq after the run:", seq1,
              "elapsed %.1f s" % elapsed)

    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")

    summary = dict(rows=len(rows), **counts, false_pass=false_pass,
                   truth_mismatch=truth_mismatch, sha_mismatch=sha_mismatch,
                   lost=missed, unlogged=unlogged, bank_sha256=bank_sha,
                   bank=bankguard,
                   seq_before=seq0, seq_after=seq1,
                   seconds=round(elapsed, 1),
                   per_row_ms=round(1000.0 * elapsed / max(1, len(rows)), 1),
                   t_reply_ms=dict(
                       median=median([r["t_reply_ms"] for r in rows]),
                       p95=p95([r["t_reply_ms"] for r in rows])),
                   t_receipt_ms=dict(
                       median=median([r["t_receipt_ms"] for r in rows]),
                       p95=p95([r["t_receipt_ms"] for r in rows])))

    # The window that has to be read: the run's own seq range, widened to cover
    # every seq a label was told about.  (A retried submission can be answered
    # with a record written before the run started -- that is dedup doing its
    # job -- so the labels, not the clock, define what must be in the read.)
    seqs = [r["bb_seq"] for r in rows if r["bb_seq"] is not None]
    lo = seq0
    hi = seq1
    if seqs:
        lo = min([seq0] + seqs)
        hi = max([seq1] + [s + 1 for s in seqs])
    if lo is not None and hi is not None and hi > lo:
        chain = L.Chain(args.port)
        try:
            n = hi - lo
            res = chain.fetch(lo, n)
        finally:
            chain.close()
        recs, ver, tail = L.records_of(res, lo)
        cc = L.crosscheck(rows, recs)
        new = [r for r in recs.values()
               if r["src"] == L.M.SRC_JUDGEFINAL and seq0 <= r["seq"] < seq1]
        summary["chain"] = dict(
            records=len(recs), window=[lo, hi], fetched=n,
            missing=len(res["missing"]), first_missing=res["missing"][:5],
            chain_ok=ver["ok"], chain_break=ver["first_break"],
            head=ver["head"], tail=tail, by_src=L.count_src(recs),
            new_judgefinal=len(new),
            crosscheck={k: v for k, v in cc.items() if k != "details"},
            detail_lines=cc["details"][:20])
        with open(os.path.splitext(args.out)[0] + ".chain.json", "w",
                  encoding="utf-8") as f:
            json.dump(dict(
                seq0=seq0, seq1=seq1, window=[lo, hi],
                records={s: r["payload"].decode("ascii", "replace")
                         for s, r in recs.items()
                         if r["src"] == L.M.SRC_JUDGEFINAL}),
                f, indent=1, sort_keys=True)

    if args.compare:
        summary["compare"] = compare_with(rows, args.compare)
        txt = os.path.splitext(args.out)[0] + "-compare.txt"
        with open(txt, "w", encoding="utf-8") as f:
            json.dump(summary["compare"], f, indent=1, sort_keys=True)

    txt = os.path.splitext(args.out)[0] + "-summary.json"
    with open(txt, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print(json.dumps(summary, indent=1, sort_keys=True))

    c = summary.get("chain", {})
    cc = c.get("crosscheck", {})
    ok = (false_pass == 0 and truth_mismatch == 0 and sha_mismatch == 0 and
          missed == 0 and unlogged == 0 and c.get("chain_ok") is True and
          c.get("missing", 1) == 0 and
          c.get("new_judgefinal") == len(rows) and
          cc.get("matched") == len(rows) and
          cc.get("field_mismatch") == 0 and
          cc.get("no_record") == 0 and cc.get("wrong_seq") == 0 and
          summary.get("bank", {}).get("digest") == bank_sha)
    cmp_ = summary.get("compare")
    if cmp_ is not None:
        ok = ok and cmp_["different"] == 0 and cmp_["missing"] == 0
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
