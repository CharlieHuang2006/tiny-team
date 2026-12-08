"""judge_client -- grade an SLM's output and write the labels.

Runs the solution on the Mac (subprocess, timeout), sends the output through the
same frames the link will carry, gets a verdict back, and writes one JSONL row
per (task, case, solution).  With ``--dry-run`` the board is the reference model
in ``judge_model.py``; no serial port is opened.

The ground truth used for the table is computed here, with its own
normalisation code -- not by calling the judge.  If both sides used the same
function, the comparison would only prove the function is deterministic.

    python3 judge_client.py --bank /tmp/s2bank --out ../实操测试数据/S2-04-dryrun.jsonl
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import judge_model as J          # noqa: E402
from bank import tasks as bank   # noqa: E402

TIMEOUT = 5.0


def truth_normalise(kind: str, data: bytes) -> bytes:
    """Ground truth, implemented here on purpose (see the module docstring)."""
    if kind == "exact":
        return data
    out = []
    for line in data.split(b"\n"):
        out.append(line.rstrip(b" \t\r"))
    while out and out[-1] == b"":
        out.pop()
    return b"\n".join(out)


def run(task_id, solution, data, workdir):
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
    ap.add_argument("--bank", required=True, help="directory with ans.bin")
    ap.add_argument("--out", required=True)
    ap.add_argument("--json-out", help="summary table (json)")
    ap.add_argument("--dry-run", action="store_true", default=True)
    args = ap.parse_args(argv)

    with open(os.path.join(args.bank, "ans.bin"), "rb") as f:
        lib = f.read()

    rows = []
    counts = dict(PASS=0, FAIL=0, UNKNOWN=0, ERROR=0, JUDGE_MISMATCH=0)
    false_pass = 0
    truth_mismatch = 0
    req = 1

    for tid in sorted(bank.CASES):
        t = bank.CASES[tid]
        for ci, case_in in enumerate(t["cases"]):
            expected = run(tid, "ref", case_in.encode("utf-8"), args.bank)
            for sol in ["ref", "wrong0", "wrong1"]:
                sub = run(tid, sol, case_in.encode("utf-8"), args.bank)
                frames = J.frames_for_submission(req, tid, ci, sub)
                chunks = []
                for fr in frames:
                    d = J.parse(fr)
                    if d["t"] == "AS1":
                        chunks.append(d["chunk"])
                assembled = b"".join(chunks)
                a = J.judge(lib, tid, ci, assembled, "A")
                b = J.judge(lib, tid, ci, assembled, "B")
                reply = J.assemble_reply(req, tid, ci, a, b)
                parsed = J.parse(reply)
                verdict = parsed.get("verdict", J.VERDICT_MISMATCH)

                truth = ("PASS" if truth_normalise(t["norm"], sub) ==
                         truth_normalise(t["norm"], expected) else "FAIL")
                if verdict == "PASS" and truth == "FAIL":
                    false_pass += 1
                if verdict != truth and verdict in ("PASS", "FAIL"):
                    truth_mismatch += 1
                counts[verdict if verdict in counts else "ERROR"] += 1

                rows.append(dict(task=tid, case=ci, solution=sol,
                                 norm=t["norm"], verdict=verdict, truth=truth,
                                 got_sha=parsed.get("got_sha", b"").hex(),
                                 reply=reply.decode("ascii").rstrip("\n")))
                req += 1

    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")

    summary = dict(labels=len(rows), **counts, false_pass=false_pass,
                   truth_mismatch=truth_mismatch,
                   bank_sha256=hashlib.sha256(lib).hexdigest())
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=1, sort_keys=True)
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0 if false_pass == 0 and truth_mismatch == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
