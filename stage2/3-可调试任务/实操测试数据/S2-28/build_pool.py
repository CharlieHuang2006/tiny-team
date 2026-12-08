#!/usr/bin/python3
"""S2-28 build_pool.py -- lay out the judge's input pool from extract.jsonl.

Same pool shape S2-24 used (pool/A###/{cand.py,entry.txt,spec.md,ref.py}).
Here one dir per assembled task: pool/M<task_id>/, cand.py = the model's src
VERBATIM, entry.txt = the problem's own entry (so gen/<entry>.py exists and a
renamed function shows up as INVALID instead of crashing the judge).
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)
PIDMAP = os.path.join(DATA, "S2-23-gary", "pid-map.json")
IN = os.path.join(HERE, "in")
POOL = os.path.join(HERE, "pool")


def main():
    pmap = {p["pid"]: p for p in json.load(open(PIDMAP))}
    rows = [json.loads(l) for l in open(os.path.join(HERE, "map.jsonl"))]
    if os.path.isdir(POOL):
        shutil.rmtree(POOL)
    os.makedirs(POOL)
    n = 0
    for r in rows:
        if r["task_id"] is None or r["kind"] != "model":
            continue
        task = json.load(open(os.path.join(IN, "%d.json" % r["task_id"])))
        p = pmap[r["pid"]]
        d = os.path.join(POOL, "M%d" % r["task_id"])
        os.makedirs(d)
        open(os.path.join(d, "cand.py"), "w", encoding="utf-8").write(task["src"])
        # entry.txt 必须是原题的入口名，不是模型自己起的名字：
        # judge 靠 entry 找 cache/<entry>.json 和 gen/<entry>.py；模型把函数改名成 f
        # 时若照抄，多个不同的题会撞在同一个 entry 上（同题 spec 不一致，judge 直接 assert 崩），
        # 改名的那份本应判 INVALID（没有定义入口函数 <原题 entry>）。
        entry = r.get("entry_task") or task["entry"]
        open(os.path.join(d, "entry.txt"), "w").write(entry + "\n")
        spec = os.path.join(DATA, p["spec"])
        open(os.path.join(d, "spec.md"), "w", encoding="utf-8").write(
            open(spec, encoding="utf-8").read())
        open(os.path.join(d, "ref.py"), "w", encoding="utf-8").write(
            open("~/s2-iso/S2-23/in/%s/ref.py" % r["pid"],
                 encoding="utf-8").read())
        n += 1
    print("pool dirs", n)


if __name__ == "__main__":
    sys.exit(main())
