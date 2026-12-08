#!/usr/bin/python3
"""S2-28 check_tasks.py -- run code/task_check.py on every assembled task.

Writes check.txt, one line per task, in task_id order:
  <task_id> OK <n> cases
  <task_id> REJECT <reason 1>; <reason 2> ...
Reasons are the checker's own sentences, copied verbatim.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.abspath(os.path.join(HERE, "..", "..", "code"))
sys.path.insert(0, CODE)

import task_check  # noqa: E402

IN = os.path.join(HERE, "in")


def main():
    tids = sorted(int(f[:-5]) for f in os.listdir(IN) if f.endswith(".json"))
    n_ok = n_rej = 0
    with open(os.path.join(HERE, "check.txt"), "w", encoding="utf-8") as f:
        for tid in tids:
            task = json.load(open(os.path.join(IN, "%d.json" % tid)))
            why = task_check.check(task)
            if why:
                n_rej += 1
                f.write("%d REJECT %s\n" % (tid, "; ".join(why)))
            else:
                n_ok += 1
                f.write("%d OK %d cases\n" % (tid, len(task["cases"])))
    print("checked %d OK %d REJECT %d" % (n_ok + n_rej, n_ok, n_rej))


if __name__ == "__main__":
    sys.exit(main())
