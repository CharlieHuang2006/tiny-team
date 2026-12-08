#!/usr/bin/python3
"""S2-25 scoring (Gary): board rows x judge verdict x injector mode.

    score.py <rows.jsonl>     # S2-25-live.jsonl (or a --dry file for a preview)

caught (per task) = any row of the task is not PASS (FAIL/ERROR/TIMEOUT/MEMORY/REJECTED).
Truth comes only from the judge (S2-24): DIFF/SUBSET/INVALID = real bug, SAME = no bug.
"""
import collections, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)


def main(path):
    mp = [json.loads(l) for l in open(os.path.join(HERE, "map.jsonl"))]
    key = {r["mid"]: r for r in map(json.loads, open(os.path.join(DATA, "S2-23", "key.jsonl")))}
    ver = {r["aid"]: r for r in map(json.loads, open(os.path.join(DATA, "S2-24", "verdict.jsonl")))}
    rows = collections.defaultdict(list)
    for l in open(path):
        r = json.loads(l)
        rows[int(r["task_id"])].append(r)
    out, ctl = [], []
    for m in mp:
        rs = rows.get(m["task_id"], [])
        finals = collections.Counter(str(r.get("final")) for r in rs)
        caught = any(r.get("final") != "PASS" for r in rs)
        rec = dict(m, n_rows=len(rs), finals=dict(finals), caught=caught)
        if m["control"]:
            ctl.append(rec)
            continue
        rec["mode"] = key[m["mid"]]["mode"]
        rec["truth"] = ver[m["aid"]]["verdict"]
        out.append(rec)
    real = [r for r in out if r["truth"] != "SAME"]
    same = [r for r in out if r["truth"] == "SAME"]
    print("rows file:", path)
    print("missing tasks:", sum(1 for r in out + ctl if r["n_rows"] == 0))
    print("controls: %d, flagged non-PASS: %d" % (len(ctl), sum(r["caught"] for r in ctl)))
    print("real bugs (judge DIFF/SUBSET/INVALID): %d, caught %d = %.1f%%" % (
        len(real), sum(r["caught"] for r in real), 100.0 * sum(r["caught"] for r in real) / max(1, len(real))))
    print("judge SAME: %d, flagged non-PASS: %d" % (len(same), sum(r["caught"] for r in same)))
    print("\nby truth class:")
    for t in ("DIFF", "SUBSET", "INVALID", "SAME"):
        g = [r for r in out if r["truth"] == t]
        if g:
            print("  %-7s %3d  caught %3d" % (t, len(g), sum(r["caught"] for r in g)))
    print("\nby injector mode (real bugs only):  mode  n  caught  rate   | SAME-labelled")
    for mo in sorted({r["mode"] for r in out}):
        g = [r for r in real if r["mode"] == mo]
        s = [r for r in same if r["mode"] == mo]
        c = sum(r["caught"] for r in g)
        print("  %s  %3d  %3d  %5.1f%%   | %d" % (mo, len(g), c, 100.0 * c / max(1, len(g)), len(s)))
    fin = collections.Counter()
    for r in real:
        if r["caught"]:
            fin.update(k for k in r["finals"] if k != "PASS")
    print("\nnon-PASS verdict kinds among caught real bugs (task may count in several):", dict(fin))
    print("\nmissed real bugs:")
    for r in real:
        if not r["caught"]:
            print("  %s %s %s %s" % (r["aid"], r["mid"], r["mode"], r["truth"]))
    with open(os.path.splitext(path)[0] + "-score.jsonl", "w") as f:
        for r in out + ctl:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
