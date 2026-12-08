#!/usr/bin/env python3
"""S2-15 第三步：找 v2 用例没覆盖到的 bug。

思路（不猜、只跑）：
  1) 12xx 与 13xx 是同一批题的**两份独立实现**（S2-12 出题人的 src / S2-17 实现者的 src）。
     两边都跑，输入用 v2 用例的"小幅扰动"（还留在 spec 的输入范围里）；
     两份实现对不上 => 至少一边在用例未覆盖的地方错了，或 spec 没说清。
  2) 15xx 只有一份实现：查 spec 明写的边界 vs src 实际行为、返回值类型、是否偷改入参。

用法：
  python3 S2-15-diff.py            # 差分 fuzz + 15xx 体检，打印摘要
  python3 S2-15-diff.py --json     # 额外把明细写成 S2-15-diff.json
"""
import copy
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SEED = 20261129
TRIALS = 40


def load(setname, tid):
    with open(os.path.join(HERE, setname, "v2", "%d.json" % tid), encoding="utf-8") as f:
        return json.load(f)


def norm(v):
    """tuple/list 归一（spec 让返回 list，但先不因类型差异误报）。"""
    if isinstance(v, (list, tuple)):
        return [norm(x) for x in v]
    return v


def call(src, entry, args):
    ns = {}
    exec(compile(src, "<src>", "exec"), ns)
    fn = ns[entry]
    argv = copy.deepcopy(args)
    out = fn(*argv)
    mutated = json.dumps(norm(argv), sort_keys=True) != json.dumps(norm(args), sort_keys=True)
    return norm(out), mutated


def atoms(v, out):
    if isinstance(v, (list, tuple)):
        for x in v:
            atoms(x, out)
    else:
        out.append(v)


SAMPLE_INTS = [0]
SAMPLE_CHARS = "ab"


def set_samples(cases):
    global SAMPLE_INTS, SAMPLE_CHARS
    vals, chars = [], ""
    for c in cases:
        a = []
        atoms(c["args"], a)
        for x in a:
            if isinstance(x, int) and not isinstance(x, bool):
                vals.append(x)
            elif isinstance(x, str):
                chars += x
    SAMPLE_INTS = sorted(set(vals)) or [0]
    SAMPLE_CHARS = "".join(sorted(set(chars))) or "ab"


def rand_value(sample, rng):
    """按用例里见过的取值来造，保证还在 spec 的输入范围里。"""
    if isinstance(sample, int) and not isinstance(sample, bool):
        lo = min(SAMPLE_INTS[0], -5)
        hi = max(max(SAMPLE_INTS), 5)
        return rng.randint(lo, min(hi, lo + 40))
    if isinstance(sample, str):
        n = rng.randint(0, min(len(sample) + 2, 6))
        return "".join(rng.choice(SAMPLE_CHARS) for _ in range(n))
    return copy.deepcopy(sample)


def mutate(args, rng):
    """小幅扰动：换一个原子、删一个元素、复制一个元素、清空一个容器。"""
    new = copy.deepcopy(args)
    holders = []

    def walk(v, parent, idx):
        holders.append((parent, idx, v))
        if isinstance(v, (list, tuple)):
            for i, x in enumerate(v):
                walk(x, v, i)

    walk(new, None, None)
    containers = [(p, i, v) for (p, i, v) in holders if isinstance(v, (list, tuple))]
    op = rng.choice(["atom", "drop", "dup", "empty"])
    if op == "atom" or not containers:
        leaves = [(p, i) for (p, i, v) in holders if p is not None and not isinstance(v, (list, tuple))]
        if not leaves:
            return None
        p, i = rng.choice(leaves)
        if isinstance(p[i], bool) or p[i] is None:
            return None
        p[i] = rand_value(p[i], rng)
    elif op == "drop":
        p, i, v = rng.choice(containers)
        if len(v) < 2:
            return None
        del v[rng.randrange(len(v))]
    elif op == "dup":
        p, i, v = rng.choice(containers)
        if len(v) < 1 or len(v) > 5:
            return None
        v.insert(rng.randrange(len(v) + 1), copy.deepcopy(v[rng.randrange(len(v))]))
    else:
        p, i, v = rng.choice(containers)
        if len(v) == 0 or p is None:
            return None
        v.clear()
    return new


def diff_pairs():
    out = []
    for tid in range(1201, 1227):
        a = load("S2-12", tid)
        b = load("S2-17", tid + 100)
        set_samples(a["cases"])
        rng = random.Random(SEED + tid)
        seen = set()
        for case in a["cases"]:
            for _ in range(TRIALS):
                args = mutate(case["args"], rng)
                if args is None:
                    continue
                key = json.dumps(norm(args), sort_keys=True)
                if key in seen or key == json.dumps(norm(case["args"]), sort_keys=True):
                    continue
                seen.add(key)
                try:
                    o1 = call(a["src"], a["entry"], args)[0]
                except Exception as e:
                    o1 = "EXC:%s" % type(e).__name__
                try:
                    o2 = call(b["src"], b["entry"], args)[0]
                except Exception as e:
                    o2 = "EXC:%s" % type(e).__name__
                if json.dumps(o1, sort_keys=True) != json.dumps(o2, sort_keys=True):
                    out.append({"task": tid, "task_b": tid + 100, "entry": a["entry"],
                                "args": args, "out_a": o1, "out_b": o2})
    return out


def health_15xx():
    """15xx 单实现体检：返回值类型、是否改入参、CPython 下和 expect 是否一致。"""
    rows = []
    for tid in range(1501, 1527):
        t = load("S2-19", tid)
        for case in t["cases"]:
            try:
                out, mutated = call(t["src"], t["entry"], case["args"])
            except Exception as e:
                rows.append({"task": tid, "case_id": case["case_id"], "kind": "raises",
                             "detail": type(e).__name__})
                continue
            if mutated:
                rows.append({"task": tid, "case_id": case["case_id"], "kind": "mutates_input"})
            if norm(out) != norm(case["expect"]):
                rows.append({"task": tid, "case_id": case["case_id"], "kind": "cpython_mismatch",
                             "detail": {"out": out, "expect": case["expect"]}})
    return rows


def main():
    pairs = diff_pairs()
    health = health_15xx()
    print("differential mismatches:", len(pairs))
    seen_tasks = {}
    for p in pairs:
        seen_tasks.setdefault((p["task"], p["entry"]), []).append(p)
    for (tid, entry), ps in sorted(seen_tasks.items()):
        print("  %d %s x%d  e.g. args=%s A=%s B=%s"
              % (tid, entry, len(ps), ps[0]["args"], ps[0]["out_a"], ps[0]["out_b"]))
    print("15xx health:", len(health))
    for h in health[:20]:
        print("  ", h)
    if "--json" in sys.argv:
        with open(os.path.join(HERE, "S2-15-diff.json"), "w", encoding="utf-8") as f:
            json.dump({"pairs": pairs, "health": health}, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
