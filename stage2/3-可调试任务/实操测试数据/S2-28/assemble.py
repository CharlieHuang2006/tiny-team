#!/usr/bin/python3
"""S2-28 assemble.py -- build the on-board task set from extracted srcs.

Copied from S2-23-gary/assemble.py (same 组法: one task per src + the problem's
FULL v2 cases, plus one control per problem built from the reference src).
Only the entry point is the one the model declared; everything else in the task
JSON is the original problem's data, untouched.

  in/<tid>.json   task_id 28001.. for model srcs, 29001..29052 for controls
  map.jsonl       task_id <-> model / pid / k / extract status / entries
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)          # .../3-可调试任务/实操测试数据
PIDMAP = os.path.join(DATA, "S2-23-gary", "pid-map.json")
IN = os.path.join(HERE, "in")


def main():
    pmap = {p["pid"]: p for p in json.load(open(PIDMAP))}
    recs = [json.loads(l) for l in open(os.path.join(HERE, "extract.jsonl"))]
    os.makedirs(IN, exist_ok=True)
    rows = []
    tid = 28000
    n_cases = 0
    for r in recs:
        if r["status"] != "OK":
            rows.append({"task_id": None, "kind": "model", "model": r["model"],
                         "pid": r["pid"], "k": r["k"], "extract": r["status"],
                         "entry_model": r.get("entry"), "entry_used": None})
            continue
        p = pmap[r["pid"]]
        task = json.load(open(os.path.join(DATA, p["task_json"])))
        entry = r["entry"] if isinstance(r["entry"], str) and r["entry"].isidentifier() else task["entry"]
        tid += 1
        obj = {"task_id": tid, "entry": entry, "src": r["src"], "cases": task["cases"]}
        json.dump(obj, open(os.path.join(IN, "%d.json" % tid), "w"), ensure_ascii=False, indent=1)
        n_cases += len(task["cases"])
        rows.append({"task_id": tid, "kind": "model", "model": r["model"], "pid": r["pid"],
                     "k": r["k"], "extract": r["status"], "entry_model": r.get("entry"),
                     "entry_used": entry, "entry_task": task["entry"],
                     "n_cases": len(task["cases"])})
    tid = 29000
    for pid in sorted(pmap):
        p = pmap[pid]
        task = json.load(open(os.path.join(DATA, p["task_json"])))
        tid += 1
        obj = {"task_id": tid, "entry": task["entry"], "src": task["src"], "cases": task["cases"]}
        json.dump(obj, open(os.path.join(IN, "%d.json" % tid), "w"), ensure_ascii=False, indent=1)
        n_cases += len(task["cases"])
        rows.append({"task_id": tid, "kind": "control", "model": None, "pid": pid,
                     "k": None, "extract": "control", "entry_model": None,
                     "entry_used": task["entry"], "entry_task": task["entry"],
                     "n_cases": len(task["cases"])})
    with open(os.path.join(HERE, "map.jsonl"), "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("model tasks %d controls %d board cases %d" % (
        sum(1 for r in rows if r["task_id"] and r["kind"] == "model"),
        sum(1 for r in rows if r["task_id"] and r["kind"] == "control"), n_cases))


if __name__ == "__main__":
    sys.exit(main())
