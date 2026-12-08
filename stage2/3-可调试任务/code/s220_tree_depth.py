#!/usr/bin/env python3
"""Measure the board's parse-tree depth for a payload with the v1.29.0 parser.

Uses the S2-09 host harness (/tmp/s209_tree2), which dumps the tree the board's
`tree_ok()` walks.  `tree_ok(pt.root, 0)` refuses when a node sits deeper than
S2_TREE_DEPTH, so the payload's depth is the deepest node's level (root = 0).

    python3 s220_tree_depth.py '<payload>'
    python3 s220_tree_depth.py --cases      # every s220_boundary case
    python3 s220_tree_depth.py --s214       # every S2-14 row's payload
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

TREE = os.environ.get("S209_TREE", "/tmp/s209_tree2")
DATA = os.path.join(HERE, "..", "实操测试数据")
ALLOWED = {"eval_input", "eval_input_2", "atom_paren", "atom_bracket",
           "testlist_comp", "testlist_star_expr", "const_object"}


def dump(payload):
    """-> the harness output as a list of (depth, text) lines.

    Every node line carries `name(...)`; a fully constant payload prints a
    single `literal const(...)` line at the root, so lines are filtered by
    shape rather than by position (the harness also prints a startup line the
    sandbox build leaves behind, which has no bracket in it).
    """
    env = dict(os.environ, S209_EXPR=payload)
    cp = subprocess.run([TREE], capture_output=True, env=env, timeout=60)
    out = cp.stdout.decode("utf-8", "replace").splitlines()
    rows = []
    for line in out:
        if "(" not in line:
            continue
        n = len(line) - len(line.lstrip(" "))
        rows.append((n // 2, line.strip()))
    return rows


def tree_depth(payload):
    rows = dump(payload)
    return max([d for d, _ in rows] or [0]), rows


def non_literal_nodes(rows):
    bad = []
    for depth, text in rows:
        name = text.split("(")[0]
        if name in ALLOWED or name.startswith(("int(", "str(", "tok(")):
            continue
        bad.append((depth, text))
    return bad


def payload_text(args, expect):
    return repr((tuple(args), expect))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--cases":
        import s220_boundary as B
        for case in B.CASES:
            depth, _rows = tree_depth(payload_text(case["args"], case["expect"]))
            print("%-18s model=%-2d tree=%-2d %s"
                  % (case["label"], case["payload_depth"], depth,
                     "legal" if case["want"] == "PASS" else "illegal"))
        return 0
    if argv and argv[0] == "--s214":
        import s214_run
        worst = (0, None)
        for name in ("S2-12", "S2-17", "S2-19"):
            tasks, _ = s214_run.load_set(os.path.join(DATA, name, "v2"))
            for task in tasks:
                for case in task["cases"]:
                    text = payload_text(case["args"], case["expect"])
                    depth, _ = tree_depth(text)
                    if depth > worst[0]:
                        worst = (depth, (name, task["task_id"],
                                         case["case_id"], text))
        print("deepest S2-14 payload: tree depth %d %r" % (worst[0], worst[1]))
        return 0
    if not argv:
        print(__doc__)
        return 2
    depth, rows = tree_depth(argv[0])
    print("depth %d" % depth)
    for d, text in rows:
        print("%s%s" % ("  " * d, text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
