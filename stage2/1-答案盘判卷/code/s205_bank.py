"""s205_bank -- all 150 bank submissions judged on the real boards.

Each row is one label: 10 tasks x 5 cases x {ref, wrong0, wrong1}.  The verdict
comes from the two boards through the coordinator; the ground truth is computed
here with its own normalisation, exactly as judge_client's --dry-run did, so
"PASS" and "true" being equal is a statement about two independent readers.

    python3 s205_bank.py --out ../实操测试数据/S2-05-bank.jsonl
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
from bank import tasks as bank   # noqa: E402

TIMEOUT = 5.0


def truth_normalise(kind, data):
    """Independent implementation -- see judge_client.py's docstring."""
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


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-04-bank"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", default=S.PORTS["coord"])
    ap.add_argument("--limit", type=int, default=0, help="smoke run: N rows")
    args = ap.parse_args(argv)

    lib = open(os.path.join(args.bank, "ans.bin"), "rb").read()
    bank_sha = hashlib.sha256(lib).hexdigest()

    rows = []
    counts = dict(PASS=0, FAIL=0, UNKNOWN=0, ERROR=0, JUDGE_MISMATCH=0)
    false_pass = 0
    truth_mismatch = 0
    sha_mismatch = 0
    missed = 0
    req = 1000
    started = time.time()

    with S.Link(args.port) as link:
        link.drain(0.5)
        for tid in sorted(bank.CASES):
            t = bank.CASES[tid]
            for ci, case_in in enumerate(t["cases"]):
                expected = run_solution(tid, "ref", case_in.encode("utf-8"),
                                        args.bank)
                for sol in ("ref", "wrong0", "wrong1"):
                    sub = run_solution(tid, sol, case_in.encode("utf-8"),
                                       args.bank)
                    reply = S.judge_once(link, req, tid, ci, sub)
                    truth = ("PASS" if truth_normalise(t["norm"], sub) ==
                             truth_normalise(t["norm"], expected) else "FAIL")
                    want_sha = hashlib.sha256(
                        truth_normalise(t["norm"], sub)).digest()
                    if reply is None:
                        verdict = "LOST"
                        got_sha = b""
                        judge = ""
                        text = ""
                        missed += 1
                    else:
                        if reply["t"] == "ASR":
                            text = "ASR|%d|%d|%d|%s|%s|%s" % (
                                reply["req"], reply["task"], reply["case"],
                                reply["verdict"], reply["got_sha"].hex(),
                                reply["judge"])
                        else:
                            text = "ASM|%d|%d|%d|%s|%s|%s" % (
                                reply["req"], reply["task"], reply["case"],
                                reply["a"], reply["b"],
                                reply["got_sha"].hex())
                        judge = reply.get("judge", "") if reply["t"] == "ASR" else ""
                        verdict = (reply["verdict"] if reply["t"] == "ASR"
                                   else J.VERDICT_MISMATCH)
                        got_sha = reply["got_sha"]
                    sha_ok = (got_sha == want_sha)
                    if not sha_ok and reply is not None:
                        sha_mismatch += 1
                    if verdict == "PASS" and truth == "FAIL":
                        false_pass += 1
                    if verdict in ("PASS", "FAIL") and verdict != truth:
                        truth_mismatch += 1
                    counts[verdict if verdict in counts else "ERROR"] += 1
                    rows.append(dict(req=req, task=tid, case=ci, solution=sol,
                                     norm=t["norm"], verdict=verdict,
                                     truth=truth,
                                     got_sha=got_sha.hex(), sha_ok=sha_ok,
                                     judge=judge,
                                     reply=text if isinstance(text, str) else ""))
                    req += 1
                    if args.limit and len(rows) >= args.limit:
                        break
                if args.limit and len(rows) >= args.limit:
                    break
            if args.limit and len(rows) >= args.limit:
                break

    elapsed = time.time() - started
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")

    summary = dict(rows=len(rows), **counts, false_pass=false_pass,
                   truth_mismatch=truth_mismatch, sha_mismatch=sha_mismatch,
                   lost=missed, bank_sha256=bank_sha,
                   seconds=round(elapsed, 1),
                   per_row_ms=round(1000.0 * elapsed / max(1, len(rows)), 1))
    txt = os.path.splitext(args.out)[0] + "-summary.json"
    with open(txt, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    print(json.dumps(summary, indent=1, sort_keys=True))
    ok = false_pass == 0 and truth_mismatch == 0 and sha_mismatch == 0 and missed == 0
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
