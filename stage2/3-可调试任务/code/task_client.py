"""task_client -- dry-run the whole bank through the Mac model.

    python3 task_client.py --dry-run [--out DIR]

No serial port is opened, no board is touched.  Each (task, solution, case)
is run twice (A and B, two separate model processes); differing verdicts or
outputs become RUN_MISMATCH and are never PASS.  The reference solution is also
checked against CPython as ground truth (the bank's `expect` values).

Output: one jsonl line per (task, solution, case) plus a summary on stdout.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import task_check           # noqa: E402
import task_model           # noqa: E402
import task_pack            # noqa: E402
from bank import tasks as bank  # noqa: E402

WALL_S = 0.6     # host backstop; > 3x the board's 200 ms limit


def strict_eq(a, b):
    if type(a) is not type(b):
        return False
    if type(a) in (list, tuple):
        if len(a) != len(b):
            return False
        return all(strict_eq(x, y) for x, y in zip(a, b))
    return a == b


def cp_truth(src, entry, args, timeout=2.0):
    """Run the source under CPython -> (ok, value_or_error)."""
    prog = ("src = %r\nentry = %r\nargs = %r\ng = {}\nexec(src, g)\n"
            "print(repr(g[entry](*args)))\n" % (src, entry, tuple(args)))
    try:
        cp = subprocess.run([sys.executable, "-I", "-c", prog],
                            capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "CPythonTimeout"
    if cp.returncode != 0:
        last = cp.stderr.decode("utf-8", "replace").strip().splitlines()
        return False, (last[-1] if last else "cpython failed")
    try:
        return True, eval(cp.stdout.decode("utf-8").strip(),
                          {"__builtins__": {}}, {})
    except Exception as e:                       # noqa: BLE001
        return False, "bad repr: %s" % e


def run_solution(tid, name, src, wall=WALL_S):
    """-> (rows, overall, reject_reasons) for one solution."""
    task = bank.task_dict(tid, src=src)
    reasons = task_check.check(task)
    if reasons:
        rows = [dict(task_id=tid, solution=name, case_id=c["case_id"],
                     verdict="REJECTED", verdict_a=None, verdict_b=None,
                     got_repr=None, exc_type=None, exc_line=None, ms=0,
                     trunc=False, run_mismatch=False, reject=reasons[0],
                     cp_ok=None)
                for c in task["cases"]]
        return rows, "REJECTED", reasons

    rows = []
    for case in task["cases"]:
        a = task_model.run_case(src, task["entry"], case["args"],
                                case["expect"], case["case_id"], wall)
        b = task_model.run_case(src, task["entry"], case["args"],
                                case["expect"], case["case_id"], wall)
        final = task_pack.final_verdict(a["verdict"], b["verdict"],
                                        a["got_repr"], b["got_repr"])
        rows.append(dict(task_id=tid, solution=name, case_id=case["case_id"],
                         verdict=final, verdict_a=a["verdict"],
                         verdict_b=b["verdict"], got_repr=a["got_repr"],
                         exc_type=a["exc_type"], exc_line=a["exc_line"],
                         ms=a["ms"], trunc=a["trunc"],
                         run_mismatch=final == "RUN_MISMATCH",
                         reject=None, cp_ok=None))
    verdicts = [r["verdict"] for r in rows]
    overall = ("PASS" if all(v == "PASS" for v in verdicts)
               else next(v for v in verdicts if v != "PASS"))
    return rows, overall, []


def _solutions(tid):
    t = bank.TASKS[tid]
    yield "ref", t["ref"], "PASS"
    for name, expect, src, _note in t["bugs"]:
        yield name, src, expect


def dry_run(outdir):
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "S2-08-dryrun.jsonl")
    all_rows = []
    ref_fail = []
    bug_pass = []
    cp_mismatch = []
    unexpected = []
    rejected = {}
    seen = set()

    for tid in sorted(bank.TASKS):
        ref = bank.task_dict(tid)
        truth = {}
        for case in ref["cases"]:
            ok, val = cp_truth(ref["src"], ref["entry"], case["args"])
            truth[case["case_id"]] = (ok, val)
            if ok and not strict_eq(val, case["expect"]):
                cp_mismatch.append(dict(task=tid, case=case["case_id"],
                                        cpython=val, expect=case["expect"]))

        for name, src, expect_verdict in _solutions(tid):
            rows, overall, reasons = run_solution(tid, name, src)
            if reasons:
                rejected["%d/%s" % (tid, name)] = reasons[0]
            for r in rows:
                if name == "ref":
                    ok, val = truth[r["case_id"]]
                    r["cp_ok"] = bool(ok and strict_eq(val, ref["cases"][
                        r["case_id"]]["expect"]))
                seen.add(r["verdict"])
                all_rows.append(r)
            if name == "ref" and overall != "PASS":
                ref_fail.append("%d: %s" % (tid, overall))
            if name != "ref" and overall == "PASS":
                bug_pass.append("%d/%s" % (tid, name))
            if name != "ref" and overall not in (expect_verdict, "PASS"):
                unexpected.append("%d/%s: got %s want %s"
                                  % (tid, name, overall, expect_verdict))

    with open(path, "w", encoding="utf-8") as f:
        for r in all_rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")

    summary = dict(
        tasks=len(bank.TASKS),
        cases=sum(len(t["cases"]) for t in bank.TASKS.values()),
        solutions=sum(1 + len(t["bugs"]) for t in bank.TASKS.values()),
        rows=len(all_rows),
        verdicts_seen=sorted(seen),
        ref_failures=ref_fail,
        bug_pass=bug_pass,
        cp_mismatch=cp_mismatch,
        unexpected=unexpected,
        rejected=rejected,
        jsonl=path,
    )
    return summary, all_rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-08 dry-run / S2-10 live client")
    ap.add_argument("--dry-run", action="store_true",
                    help="Mac model, no serial port (S2-08, unchanged)")
    ap.add_argument("--live", action="store_true",
                    help="real serial: the A/B double run through the "
                         "coordinator (S2-10; see s210_live.py --help)")
    ap.add_argument("--out", default=os.path.join(
        HERE, "..", "实操测试数据"))
    ap.add_argument("--mode", default="bank",
                    help="live mode: bank/dropA/dropB/dedup/spoof/hang/mismatch")
    ap.add_argument("--heartbeat-every", type=int, default=0)
    ap.add_argument("--tasks", default="")
    ap.add_argument("--case", type=int, default=0)
    ap.add_argument("--boot-wait", type=float, default=15.0)
    ap.add_argument("--mismatch-count", type=int, default=10)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if args.live == args.dry_run:
        ap.error("pick exactly one of --dry-run / --live")
    if args.live:
        # One engine, two entry points: the live path is s210_live.py (the
        # ticket's "real serial mode"), kept there because it is also what
        # runs the drop/injection/dedup/spoof/hang modes.
        import s210_live
        live = ["--mode", args.mode,
                "--out", os.path.join(args.out,
                                      "S2-10-%s.jsonl" % args.mode),
                "--case", str(args.case),
                "--boot-wait", str(args.boot_wait),
                "--mismatch-count", str(args.mismatch_count)]
        if args.heartbeat_every:
            live += ["--heartbeat-every", str(args.heartbeat_every)]
        if args.tasks:
            live += ["--tasks", args.tasks]
        if args.quiet:
            live += ["--quiet"]
        return s210_live.main(live)
    if not task_model.available():
        print("model missing: %s" % task_model.model_path(), file=sys.stderr)
        return 2
    summary, _rows = dry_run(os.path.abspath(args.out))
    print(json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True))
    bad = summary["ref_failures"] or summary["bug_pass"] or \
        summary["cp_mismatch"] or summary["unexpected"]
    return 1 if bad else 0



if __name__ == "__main__":
    raise SystemExit(main())

