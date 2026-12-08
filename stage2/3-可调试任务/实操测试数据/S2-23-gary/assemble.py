#!/usr/bin/python3
"""S2-23 -> S2-24 / S2-25 fixture assembly (Gary, mechanical; no judging here).

Reads the injector's out/mut/*.py, strips comments (they may name the mode),
shuffles with a fixed seed, and writes:
  - judge pool  ~/s2-iso/S2-24/pool/A###/{spec.md,ref.py,cand.py,entry.txt}
  - board set   ../S2-25/in/<task_id>.json  (cand src + the problem's FULL v2 cases)
                plus one control per problem (ref src, task_id 29001..)
  - map         map.jsonl  (aid, mid, pid, task_id, control)  -- judge never sees it
"""
import io, json, os, random, re, sys, tokenize

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.dirname(HERE)
ISO = "~/s2-iso"
MUT = os.path.join(ISO, "S2-23", "out", "mut")
POOL = os.path.join(ISO, "S2-24", "pool")
BOARD = os.path.join(DATA, "S2-25", "in")


def strip_comments(src):
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
        out = [t for t in toks if t.type != tokenize.COMMENT]
        s = tokenize.untokenize(out)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        s = "\n".join(l for l in src.split("\n") if not l.lstrip().startswith("#"))
        s = re.sub(r"[ \t]+#[^\n'\"]*$", "", s, flags=re.M)
    return "\n".join(l.rstrip() for l in s.split("\n")).rstrip("\n") + "\n"


def main():
    pmap = {p["pid"]: p for p in json.load(open(os.path.join(HERE, "pid-map.json")))}
    mids = sorted(f[:-3] for f in os.listdir(MUT) if f.endswith(".py"))
    rng = random.Random(2023)
    rng.shuffle(mids)
    os.makedirs(POOL, exist_ok=True)
    os.makedirs(BOARD, exist_ok=True)
    rows = []
    for i, mid in enumerate(mids, 1):
        pid = mid.split("-")[0]
        p = pmap[pid]
        task = json.load(open(os.path.join(DATA, p["task_json"])))
        cand = strip_comments(open(os.path.join(MUT, mid + ".py")).read())
        aid = "A%03d" % i
        d = os.path.join(POOL, aid)
        os.makedirs(d, exist_ok=True)
        open(os.path.join(d, "spec.md"), "w").write(open(os.path.join(DATA, p["spec"])).read())
        open(os.path.join(d, "ref.py"), "w").write(task["src"])
        open(os.path.join(d, "cand.py"), "w").write(cand)
        open(os.path.join(d, "entry.txt"), "w").write(task["entry"] + "\n")
        tid = 25000 + i
        json.dump({"task_id": tid, "entry": task["entry"], "src": cand, "cases": task["cases"]},
                  open(os.path.join(BOARD, "%d.json" % tid), "w"), ensure_ascii=False, indent=1)
        rows.append({"aid": aid, "mid": mid, "pid": pid, "task_id": tid, "control": False})
    for k, pid in enumerate(sorted(pmap), 1):
        p = pmap[pid]
        task = json.load(open(os.path.join(DATA, p["task_json"])))
        tid = 29000 + k
        json.dump({"task_id": tid, "entry": task["entry"], "src": task["src"], "cases": task["cases"]},
                  open(os.path.join(BOARD, "%d.json" % tid), "w"), ensure_ascii=False, indent=1)
        rows.append({"aid": None, "mid": None, "pid": pid, "task_id": tid, "control": True})
    with open(os.path.join(HERE, "map.jsonl"), "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print("mutants", len(mids), "controls", len(pmap), "board tasks", len(rows),
          "board cases", sum(len(json.load(open(os.path.join(BOARD, "%d.json" % r["task_id"])))["cases"]) for r in rows))


if __name__ == "__main__":
    sys.exit(main())
