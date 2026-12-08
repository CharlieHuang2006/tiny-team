"""task_model -- run one task case through the sandboxed MicroPython model.

    from task_model import run_task
    rows = run_task(task_dict)          # one row per case

The model is the unix-port binary built by `mpy_sandbox/build_unix_model.sh`
(pinned tag v1.29.0, same sandbox header as the ESP32 embed build).  It is a
subprocess per case: the board gives each case a fresh fixed heap, and a fresh
process is the faithful Mac stand-in.  No board, no serial port, no network.

Wire-free by design: the case is passed as Python literals (the board parser
does the same, 框架.md §4), so the model does not need json/io -- both are on
the sandbox ban list.
"""
import ast
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "mpy_sandbox", "runner.py")

sys.path.insert(0, HERE)

import task_check  # noqa: E402

DEFAULT_MODEL = os.path.expanduser(
    "~/esp/mpy-build/unix-sandbox/build/micropython-sandbox")
MODEL = os.environ.get("S2_MICROPYTHON", DEFAULT_MODEL)

HEAP_KB = 256          # fixed GC heap, same number as the board plan
WALL_S = 2.0           # host backstop; the board's real limit is 200 ms
LIMIT_MS = 200
MAX_REPR = 256

_runner_src = None


def runner_source():
    global _runner_src
    if _runner_src is None:
        with open(RUNNER, "r", encoding="utf-8") as f:
            _runner_src = f.read()
    return _runner_src


def model_path():
    return MODEL


def available():
    return os.path.isfile(MODEL) and os.access(MODEL, os.X_OK)


def model_version():
    cp = subprocess.run([MODEL, "-c", "import sys; print(sys.version)"],
                        capture_output=True, timeout=10)
    return cp.stdout.decode("utf-8", "replace").strip()


def _program(src, entry, args, expect, index):
    # repr() of int/str/bool/None/list/tuple is valid MicroPython source.
    pre = ("SRC = %r\nENTRY = %r\nARGS = %r\nEXPECT = %r\nCASE = %d\n"
           % (src, entry, tuple(args), expect, index))
    return pre + runner_source()


def _parse_line(stdout):
    for line in stdout.splitlines():
        if line.startswith("M|"):
            parts = line.split("|")
            if len(parts) != 7:
                continue
            _, idx, verdict, hexs, exc, ms, trunc = parts
            got = None
            if hexs != "-":
                try:
                    got = bytes.fromhex(hexs).decode("utf-8")
                except ValueError:
                    got = "<undecodable>"
            return {
                "case_id": int(idx),
                "verdict": verdict,
                "got_repr": got,
                "exc_type": exc or None,
                "exc_line": None,
                "ms": int(ms),
                "trunc": bool(int(trunc)),
            }
    return None


def _exc_line(stderr):
    # sys.print_exception output ends with the innermost frame.
    hits = re.findall(r'line (\d+)', stderr)
    return int(hits[-1]) if hits else None


def run_case(src, entry, args, expect, index=0, timeout=WALL_S):
    """-> row dict; never raises for task-level failures."""
    if not available():
        raise RuntimeError("MicroPython model not built at %s "
                           "(run mpy_sandbox/build_unix_model.sh)" % MODEL)
    text = _program(src, entry, args, expect, index)
    with tempfile.TemporaryDirectory(prefix="s2mpy-") as td:
        path = os.path.join(td, "case.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            cp = subprocess.run(
                [MODEL, "-X", "heapsize=%dk" % HEAP_KB, path],
                capture_output=True, timeout=timeout, cwd=td)
        except subprocess.TimeoutExpired:
            return dict(case_id=index, verdict="TIMEOUT", got_repr=None,
                        exc_type="Timeout", exc_line=None,
                        ms=int(timeout * 1000), trunc=False)
    out = cp.stdout.decode("utf-8", "replace")
    err = cp.stderr.decode("utf-8", "replace")
    row = _parse_line(out)
    if row is None:
        return dict(case_id=index, verdict="ERROR", got_repr=None,
                    exc_type="RunnerCrash", exc_line=None, ms=None,
                    trunc=False, stderr=err[-400:])
    if row["verdict"] == "ERROR":
        # sys.print_exception() writes to mp_plat_print, i.e. stdout on this
        # port; look in both streams rather than assuming.
        row["exc_line"] = _exc_line(out + "\n" + err)
    return row


def run_task(task, timeout=WALL_S):
    """Run every case of a task (validated dict) -> list of rows."""
    rows = []
    for case in task["cases"]:
        rows.append(run_case(task["src"], task["entry"], case["args"],
                             case["expect"], case["case_id"], timeout))
    return rows


def run_wire_case(src, payload_text, index=0, timeout=WALL_S):
    """Run one case from the *wire* payload text, and refuse non-literals.

    This is the Mac half of the S2-09 injection fix.  The payload arrives on
    the same wire as the source, so it is checked as a parse tree before
    anything is evaluated: a payload that is not a literal is REJECTED here
    exactly as the board rejects it, and it is never compiled or run.
    """
    why = task_check.literal_payload_reasons(payload_text)
    if why:
        return dict(case_id=index, verdict="REJECTED", got_repr=None,
                    exc_type="payload_not_literal", exc_line=None, ms=0,
                    trunc=False, reject=why[0])
    value = ast.literal_eval(payload_text)
    if (not isinstance(value, tuple) or len(value) != 2
            or not isinstance(value[0], tuple)):
        return dict(case_id=index, verdict="REJECTED", got_repr=None,
                    exc_type="payload_shape", exc_line=None, ms=0,
                    trunc=False, reject="payload: expected (args_tuple, expect)")
    args, expect = value
    return run_case(src, task_check.first_def(src), list(args), expect, index,
                    timeout)


def main(argv=None):
    import json
    import argparse
    ap = argparse.ArgumentParser(description="run a task file through the model")
    ap.add_argument("task", help="JSON task file")
    ap.add_argument("--timeout", type=float, default=WALL_S)
    args = ap.parse_args(argv)
    with open(args.task, "r", encoding="utf-8") as f:
        task = json.load(f)
    for row in run_task(task, args.timeout):
        print(json.dumps(row, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
