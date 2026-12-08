"""Run one bank solution on one input, in its own process.

The judge never runs SLM code; the *Mac* runs it, in a subprocess with a
timeout, and copies the output.  Keeping the runner separate is what makes that
literal: a solution that loops forever dies with the timeout instead of hanging
the packer.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from bank import tasks  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", type=int, required=True)
    ap.add_argument("--solution", default="ref",
                    help="ref | wrong0 | wrong1")
    ap.add_argument("--input", required=True)
    args = ap.parse_args(argv)

    t = tasks.CASES[args.task]
    if args.solution == "ref":
        fn = t["solve"]
    else:
        idx = int(args.solution.replace("wrong", ""))
        fn = t["wrong"][idx]

    with open(args.input, "rb") as f:
        data = f.read().decode("utf-8")
    out = fn(data)
    sys.stdout.buffer.write(out.encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
