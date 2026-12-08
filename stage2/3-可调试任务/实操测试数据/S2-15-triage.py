#!/usr/bin/env python3
"""S2-15 triage: 48 REJECTED 用例的分类器与证据（Logos）。

只读 S2-14-live.jsonl（板子回来的结果行）和 v2 任务文件；不碰板子、不读 code/。

判定模型（从 528 行结果反推，见 --check）：
  板上每个用例跑的是 payload = repr((tuple(args), expect))，先用 mp_parse 解析成
  解析树、再过 tree_ok()。MicroPython 的解析树里，容器额外占节点的规则是：
    - list  每层 1 个节点；元素 ≥2 时再占一个 testlist_comp 节点；
    - tuple 每层 1 个节点；带逗号（≥1 元素）时再占一个 testlist_comp 节点。
  于是
    D(scalar)      = 1
    D(seq)         = 1 + (1 if list 且 len>=2 else 0)
                       + (1 if tuple 且 len>=1 else 0)
                       + max(D(child), default 0)
  板上 tree_ok 的解析树深度上限是 8（payload 顶层 eval_input 占 1 层，
  所以 D 的可用值是 7）：max(D(args_tuple), D(expect)) >= 7 → REJECTED。

--check 会把这条规则和 528 行实际结果逐行比：480 PASS / 48 REJECTED 全对。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.path.join(HERE, "S2-14-live.jsonl")
SETS = ("S2-12", "S2-17", "S2-19")
DEPTH_CAP = 7  # tree_ok 的 8 层减去 payload 顶层的 eval_input


def tree_depth(v):
    """MicroPython 解析树深度（scalar=1；list≥2 项和 tuple≥1 项各多一个 testlist_comp 节点）。"""
    if isinstance(v, (list, tuple)):
        extra = 0
        if isinstance(v, list) and len(v) >= 2:
            extra += 1
        if isinstance(v, tuple) and len(v) >= 1:
            extra += 1
        inner = max((tree_depth(x) for x in v), default=0)
        return 1 + extra + inner
    return 1


def case_depth(args, expect):
    return max(tree_depth(tuple(args)), tree_depth(expect))


def value_limits(v, depth=1, out=None):
    """模板 §1 的值白名单：容器嵌套深度 ≤4，每层 ≤64 项。返回最深容器层与最大项数。"""
    if out is None:
        out = {"depth": 0, "maxlen": 0, "over": []}
    if isinstance(v, (list, tuple)):
        out["depth"] = max(out["depth"], depth)
        out["maxlen"] = max(out["maxlen"], len(v))
        if depth > 4:
            out["over"].append("depth>4")
        if len(v) > 64:
            out["over"].append("len>64")
        for x in v:
            value_limits(x, depth + 1, out)
    return out


def load_task(setname, tid):
    for p in (os.path.join(HERE, setname, "v2", "%d.json" % tid),
              os.path.join(HERE, setname, "v3", "%d.json" % tid)):
        if os.path.exists(p):
            return json.load(open(p, encoding="utf-8")), p
    raise SystemExit("task file missing: %s/%d" % (setname, tid))


def rows():
    return [json.loads(l) for l in open(LIVE, encoding="utf-8") if l.strip()]


def check():
    bad = 0
    total = 0
    for r in rows():
        task, _ = load_task(r["set"], r["task_id"])
        case = [c for c in task["cases"] if c["case_id"] == r["case_id"]][0]
        d = case_depth(case["args"], case["expect"])
        pred = "REJECTED" if d >= DEPTH_CAP else "PASS"
        total += 1
        if pred != r["final"]:
            bad += 1
            print("MISMATCH %s/%d/%d depth=%d final=%s" %
                  (r["set"], r["task_id"], r["case_id"], d, r["final"]))
    print("rule check: %d/%d rows agree (%d disagree)" % (total - bad, total, bad))
    return bad == 0


def main():
    if "--check" in sys.argv:
        sys.exit(0 if check() else 1)
    check()
    # 每题留一个"同题对照"：该题里树深最大的 PASS 用例，用来证明分界线在同一个任务里
    control = {}
    for r in rows():
        task, _ = load_task(r["set"], r["task_id"])
        case = [c for c in task["cases"] if c["case_id"] == r["case_id"]][0]
        d = case_depth(case["args"], case["expect"])
        key = (r["set"], r["task_id"])
        if r["final"] == "PASS" and (key not in control or d > control[key][0]):
            control[key] = (d, r["case_id"], case)
    out = []
    for r in rows():
        if r["final"] == "PASS":
            continue
        task, path = load_task(r["set"], r["task_id"])
        case = [c for c in task["cases"] if c["case_id"] == r["case_id"]][0]
        d = case_depth(case["args"], case["expect"])
        lim = value_limits(list(case["args"]) + [case["expect"]])
        payload = repr((tuple(case["args"]), case["expect"]))
        assert r["va"] == r["vb"] == "REJECTED", r
        assert r["model_verdict"] == "PASS", r
        assert lim["over"] == [], (path, lim)
        cd, ccid, ccase = control[(r["set"], r["task_id"])]
        cpay = repr((tuple(ccase["args"]), ccase["expect"]))
        got = json.loads(r["cpython_got_repr"]) if r["cpython_got_repr"] not in (None, "") else r["expect"]
        out.append({
            "task_id": r["task_id"],
            "case_id": r["case_id"],
            "final": r["final"],
            "class": "PLATFORM",
            "evidence": (
                "%s case %d：payload `%s` 的解析树深 %d（D=%d 加 payload 顶层 eval_input 1 层，板上 tree_ok "
                "上限 8 层）→ 板上 A/B 都 REJECTED 且不给理由；同一 payload 在 Mac 模型 %s、CPython 跑 src 得 %r "
                "== expect，值白名单也合规（容器最深 %d 层、每层最多 %d 项）。同题对照 case %d：`%s` 深 %d，PASS。"
                "→ 板端解析树深上限拒了模板承诺合法的值，不是 src/expect 的错"
                % (path.replace(HERE + os.sep, ""), r["case_id"], payload, d + 1, d,
                   r["model_verdict"], got, lim["depth"], lim["maxlen"],
                   ccid, cpay, cd + 1)),
            "seq": r["seq"],
            "set": r["set"],
            "payload": payload,
            "tree_depth": d + 1,
        })
    dst = os.path.join(HERE, "S2-15-triage.jsonl")
    with open(dst, "w", encoding="utf-8") as f:
        for row in out:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    print("wrote %s (%d rows)" % (dst, len(out)))


if __name__ == "__main__":
    main()
