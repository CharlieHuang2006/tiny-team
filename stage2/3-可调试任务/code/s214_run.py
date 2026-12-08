#!/usr/bin/env python3
"""s214_run -- S2-14: one row per (task, case) for a Logos task set.

    python3 s214_run.py --set-dir ../实操测试数据/S2-12/v2 --dry
    python3 s214_run.py --set-dir ../实操测试数据/S2-17/v2 --dry --set S2-17

`--dry` is the model (A and B, two processes, the same pair rule the boards
use) plus CPython.  No serial port is opened, no board is touched.

`--live` is the S2-14 steps 2-4 board run: the same rows, but final/va/vb/
got_sha/seq come from `s210_live.Runner` -- one MTX and one MTFR per case,
the coordinator pairing A and B exactly as in S2-10.

Columns are the ticket's, plus `set`:

    set, task_id, case_id, expect, final, va, vb, got_sha,
    model_verdict, model_got_sha, cpython_got_repr, run, seq

`expect` is the case's own expected value; `cpython_got_repr` is what CPython
actually returns for the same source (S2-15's triage reads expect, final and
cpython_got_repr together -- this script does not decide who is buggy).
`run` is one dispatch per task: all cases of a task share it, exactly like a
bank solution does, so the card gets one row per (task, case) per dispatch.

A task that fails `task_check.check()` is still one REJECTED row per case, not
a missing task and not a crash.
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import task_check    # noqa: E402
import task_client   # noqa: E402
import task_model    # noqa: E402
import task_pair     # noqa: E402
import task_pack     # noqa: E402

DATA = os.path.join(HERE, "..", "实操测试数据")
SET_RE = re.compile(r"^S2-\d+$")


def set_name_for(path, explicit=None):
    """`--set` wins; otherwise the parent directory (`.../S2-17/v2` -> S2-17)."""
    if explicit:
        return explicit
    name = os.path.basename(os.path.dirname(os.path.abspath(path).rstrip("/")))
    if not SET_RE.match(name):
        raise ValueError("cannot guess the set name from %s; pass --set"
                         % path)
    return name


def load_set(path):
    """-> (tasks sorted by task_id, problems).

    A file is a task only if it is `<int>.json`; MANIFEST/check files are
    ignored.  A task whose id does not match its file name is refused (that
    is a packaging bug, not a task).  A task that fails task_check stays in
    `tasks` -- it must still show up as REJECTED rows -- and is also listed in
    `problems` with the teacher-style reasons.
    """
    tasks, problems = [], []
    for name in sorted(os.listdir(path)):
        if not name.endswith(".json") or not name[:-5].isdigit():
            continue
        want = int(name[:-5])
        full = os.path.join(path, name)
        try:
            with open(full, "r", encoding="utf-8") as f:
                task = json.load(f)
        except (OSError, ValueError) as e:
            problems.append(dict(file=name, task_id=want,
                                 reasons=["task: unreadable json (%s)" % e]))
            continue
        if not isinstance(task, dict) or task.get("task_id") != want:
            problems.append(dict(
                file=name, task_id=want,
                reasons=["task_id: %r does not match file name %s"
                         % (task.get("task_id") if isinstance(task, dict)
                            else task, name)]))
            continue
        why = task_check.check(task)
        if why:
            problems.append(dict(file=name, task_id=want, reasons=why))
        tasks.append(task)
    tasks.sort(key=lambda t: t["task_id"])
    return tasks, problems


def _model_once(task, case):
    return task_model.run_case(task["src"], task["entry"], case["args"],
                               case["expect"], case["case_id"])


def model_view(task, case):
    """The Mac's A/B pair for one case -- the same rule as the coordinator.

    Two separate processes, because the board gives every case a fresh heap and
    a fresh interpreter; one process would let a task's globals leak into the
    second "board".
    """
    a = _model_once(task, case)
    b = _model_once(task, case)
    final = task_pack.final_verdict(a["verdict"], b["verdict"],
                                    a["got_repr"], b["got_repr"])
    if final == "RUN_MISMATCH" or a["got_repr"] is None:
        sha = task_pair.ABSENT
    else:
        sha = task_pair.got_sha(a["got_repr"])
    return dict(model_verdict=final, va=a["verdict"], vb=b["verdict"],
                got_sha=sha, model_got_sha=sha, model_got_repr=a["got_repr"],
                model_ms=a["ms"])


CPYTHON_WALL_S = 5.0     # the S2-14 live run had one 2 s wall trip under load


def cpython_view(task, case):
    """-> (repr of the true value, or None when CPython itself raised).

    A timeout is a fact about the host, not about the task, so it is asked
    once more; a real exception is a fact about the task and is not retried.
    """
    args = (task["src"], task["entry"], case["args"])
    ok, val = task_client.cp_truth(*args, timeout=CPYTHON_WALL_S)
    if not ok and val == "CPythonTimeout":
        ok, val = task_client.cp_truth(*args, timeout=CPYTHON_WALL_S)
    return (repr(val) if ok else None), ok, val


def _row(set_name, task, case, run, final, va, vb, got_sha,
         model_verdict, model_got_sha, cp_repr, seq=None):
    return dict(set=set_name, task_id=task["task_id"],
                case_id=case["case_id"], expect=case["expect"],
                final=final, va=va, vb=vb, got_sha=got_sha,
                model_verdict=model_verdict, model_got_sha=model_got_sha,
                cpython_got_repr=cp_repr, run=run, seq=seq)


def dry_rows(tasks, set_name):
    """Model + CPython rows.  Nothing here can open a board."""
    rows = []
    for task in tasks:
        run = task_pair.run_id(task["src"])
        why = task_check.check(task)
        for case in task["cases"]:
            cp_repr, _ok, _val = cpython_view(task, case)
            if why:
                rows.append(_row(set_name, task, case, run, "REJECTED",
                                 "REJECTED", "REJECTED", task_pair.ABSENT,
                                 "REJECTED", task_pair.ABSENT, cp_repr))
                continue
            mv = model_view(task, case)
            rows.append(_row(set_name, task, case, run, mv["model_verdict"],
                             mv["va"], mv["vb"], mv["got_sha"],
                             mv["model_verdict"], mv["model_got_sha"],
                             cp_repr))
    return rows


def _same_repr(value, text):
    """Is `repr(value)` exactly what CPython printed?

    repr is canonical for int/str/bool/None/list/tuple, which is the whole
    value domain (task_check refuses everything else), so the string compare
    is a value compare without a second column.
    """
    return text is not None and repr(value) == text


def summarize(rows, problems):
    finals = {}
    for r in rows:
        key = "no_reply" if r["final"] is None else r["final"]
        finals[key] = finals.get(key, 0) + 1
    cp_mismatch = [dict(task_id=r["task_id"], case_id=r["case_id"],
                        set=r["set"], expect=r["expect"],
                        cpython_got_repr=r["cpython_got_repr"])
                   for r in rows
                   if not _same_repr(r["expect"], r["cpython_got_repr"])]
    model_vs_cp = []
    for r in rows:
        if r["final"] in ("REJECTED", None):
            continue
        model_says_right = r["final"] == "PASS"
        cp_says_right = _same_repr(r["expect"], r["cpython_got_repr"])
        if model_says_right != cp_says_right:
            model_vs_cp.append(dict(task_id=r["task_id"],
                                    case_id=r["case_id"], set=r["set"],
                                    final=r["final"],
                                    cpython_got_repr=r["cpython_got_repr"],
                                    expect=r["expect"]))
    return dict(rows=len(rows), tasks=len({(r["set"], r["task_id"])
                                           for r in rows}),
                rows_per_set={s: sum(1 for r in rows if r["set"] == s)
                              for s in sorted({r["set"] for r in rows})},
                finals=finals,
                model_vs_cpython=model_vs_cp,
                cpython_mismatch=cp_mismatch,
                problems=problems)


def write_jsonl(path, rows):
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")


def run_dry(set_dir, set_name=None):
    """-> (rows, problems); target = set_name or the parent directory name."""
    tasks, problems = load_set(set_dir)
    return dry_rows(tasks, set_name_for(set_dir, set_name)), problems


def live_rows(runner, tasks, set_name, verbose=True):
    """The board half (steps 2-4): final/va/vb/got_sha/seq come from the wire.

    Model and CPython are measured first, so every row carries the comparison
    columns S2-15 needs even when a board never answers (final None = the
    coordinator saw nobody, which is a transport fact, not a verdict).
    """
    rows = []
    for task in tasks:
        run = task_pair.run_id(task["src"])
        why = task_check.check(task)
        if why:
            # Packing it would only produce a REJECTED board row; say so here.
            for case in task["cases"]:
                cp_repr, _ok, _val = cpython_view(task, case)
                rows.append(_row(set_name, task, case, run, "REJECTED",
                                 "REJECTED", "REJECTED", task_pair.ABSENT,
                                 "REJECTED", task_pair.ABSENT, cp_repr))
            continue
        views = {}
        for case in task["cases"]:
            cp_repr, _ok, _val = cpython_view(task, case)
            views[case["case_id"]] = (model_view(task, case), cp_repr)
        shipped = dict(task)
        shipped["run"] = run
        src_frames, case_frames = _split_frames(task_pack.pack_task(shipped))
        for f in src_frames:
            runner.link.send(f)
        for cid, frs in case_frames:
            case = [c for c in task["cases"] if c["case_id"] == cid][0]
            mv, cp_repr = views[cid]
            got = runner.run_case(task["task_id"], cid, frs, "impl", run,
                                  prelude=src_frames)
            rows.append(_row(set_name, task, case, run, got["final"],
                             got["va"], got["vb"], got["got_sha"],
                             mv["model_verdict"], mv["model_got_sha"],
                             cp_repr, seq=got["bb_seq"]))
            if verbose:
                sys.stderr.write("[%5d c%d] %-12s seq=%s%s\n" % (
                    task["task_id"], cid, got["final"], got["bb_seq"],
                    " UNLOGGED" if got.get("unlogged") else ""))
    return rows


def _split_frames(frames):
    """s210_live.split_frames, imported lazily: the dry path never loads the
    serial module (or anything that could open a board)."""
    import s210_live
    return s210_live.split_frames(frames)


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-14 task-set runner")
    ap.add_argument("--set-dir", action="append", required=True,
                    help="directory of <task_id>.json task files; repeat it "
                         "to put several sets in one output file")
    ap.add_argument("--set", default="",
                    help="set name written to every row (default: parent dir; "
                         "only with a single --set-dir)")
    ap.add_argument("--dry", action="store_true",
                    help="model + CPython only; no serial port")
    ap.add_argument("--live", action="store_true",
                    help="the board run through the coordinator (S2-14 2-4)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    if args.dry == args.live:
        ap.error("pick exactly one of --dry / --live")
    if args.set and len(args.set_dir) != 1:
        ap.error("--set names one set; with several --set-dir use the "
                 "parent directory names")
    pairs = [(d, set_name_for(d, args.set or None)) for d in args.set_dir]

    suffix = "dry" if args.dry else "live"
    out = args.out or os.path.join(DATA, "S2-14-%s.jsonl" % suffix)
    rows, problems, tasks_total = [], [], 0

    def absorb(set_dir):
        nonlocal tasks_total
        tasks, probs = load_set(set_dir)
        tasks_total += len(tasks)
        problems.extend(probs)
        return tasks

    if args.dry:
        for set_dir, set_name in pairs:
            rows.extend(dry_rows(absorb(set_dir), set_name))
        summary = summarize(rows, problems)
    else:
        import s210_live
        link = s210_live.Link(s210_live.COORD)
        runner = s210_live.Runner(link, {}, verbose=not args.quiet)
        try:
            link.drain(0.5)
            if not runner.select_target("X"):
                raise SystemExit("coordinator did not answer MTT|X")
            for set_dir, set_name in pairs:
                rows.extend(live_rows(runner, absorb(set_dir), set_name,
                                      verbose=not args.quiet))
        finally:
            link.close()
        summary = summarize(rows, problems)
        summary["unlogged"] = sum(1 for r in rows if r["seq"] is None)

    write_jsonl(out, rows)
    summary.update(mode=suffix, out=os.path.abspath(out),
                   sets=[name for _d, name in pairs],
                   tasks_in_set=tasks_total)
    if not args.quiet:
        print(json.dumps(summary, ensure_ascii=False, indent=1,
                         sort_keys=True))
    # A wrong answer in the set is a row, not a failed run.  Only a set that
    # could not be read or packed makes this a non-zero exit.
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
