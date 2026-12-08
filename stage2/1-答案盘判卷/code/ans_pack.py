"""ans_pack -- run the bank and pack it into the two files the card holds.

    python3 ans_pack.py --out ../实操测试数据/S2-04-bank

Everything is derived by *running* the reference solutions in subprocesses with
a timeout, so the expected hashes cannot drift from the solutions the Mac will
use to grade itself.  The packer prints the bank digest; S2-05 compares that
value with what the board reports after an upload.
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

NORM = {"exact": J.NORM_EXACT, "rstrip_lines": J.NORM_RSTRIP}
TIMEOUT = 5.0


def run(task_id, solution, data, workdir):
    path = os.path.join(workdir, "_in.txt")
    with open(path, "wb") as f:
        f.write(data)
    cp = subprocess.run(
        [sys.executable, os.path.join(HERE, "bank", "run_solution.py"),
         "--task", str(task_id), "--solution", solution, "--input", path],
        capture_output=True, timeout=TIMEOUT)
    if cp.returncode != 0:
        raise RuntimeError("task %d %s failed: %s"
                           % (task_id, solution, cp.stderr.decode()[:200]))
    return cp.stdout


def build(workdir):
    """-> (library bytes, list of case rows)."""
    entries = []
    rows = []
    for tid in sorted(bank.CASES):
        t = bank.CASES[tid]
        norm = NORM[t["norm"]]
        for ci, data in enumerate(t["cases"]):
            want = run(tid, "ref", data.encode("utf-8"), workdir)
            entries.append((tid, ci, norm, J.out_hash(norm, want)))
            rows.append(dict(task=tid, case=ci, norm=t["norm"],
                             expected_hex=want.hex(),
                             expected_sha=J.out_hash(norm, want).hex()))
    return J.pack_library(entries), rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="directory for ans.bin / ans.man")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    os.makedirs(args.out, exist_ok=True)
    lib, rows = build(args.out)
    man = J.manifest_bytes(lib)
    with open(os.path.join(args.out, "ans.bin"), "wb") as f:
        f.write(lib)
    with open(os.path.join(args.out, "ans.man"), "wb") as f:
        f.write(man)
    with open(os.path.join(args.out, "cases.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1, sort_keys=True)

    summary = dict(tasks=len(bank.CASES), cases=len(rows),
                   entries=J.lib_count(lib), bytes=len(lib),
                   bank_sha256=hashlib.sha256(lib).hexdigest(),
                   out=args.out)
    print(json.dumps(summary, indent=1, sort_keys=True)
          if args.json else
          "tasks %(tasks)d  cases %(cases)d  entries %(entries)d  "
          "ans.bin %(bytes)d B\nbank sha256 = %(bank_sha256)s"
          % summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
