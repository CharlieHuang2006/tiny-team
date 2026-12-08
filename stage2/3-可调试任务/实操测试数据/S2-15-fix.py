#!/usr/bin/env python3
"""S2-15 第二步：给 PLATFORM 的题出 v3（只改用例，src 一字不动），并跑 task_check + task_model。

用法：
  python3 S2-15-fix.py            # 生成 v3 + fix-log，并逐个跑 code/task_check.py / task_model.py
  python3 S2-15-fix.py --dry      # 只算不写

判据（与 S2-15-triage.py 同一个模型，528/528 全对）：
  板上 tree_ok 的解析树深上限 8；payload = repr((tuple(args), expect)) 顶层 eval_input 占 1 层，
  所以 max(D(args_tuple), D(expect)) 必须 <= 6 才稳过（D=7 起板上 REJECTED）。
"""
import json
import os
import subprocess
import sys
import tempfile
from importlib.util import module_from_spec, spec_from_file_location

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.join(os.path.dirname(HERE), "code")
SAFE_DEPTH = 6          # max(D(args_tuple), D(expect)) <= 6

_spec = spec_from_file_location("triage", os.path.join(HERE, "S2-15-triage.py"))
triage = module_from_spec(_spec)
_spec.loader.exec_module(triage)
tree_depth = triage.tree_depth
value_limits = triage.value_limits

# 每题的替换用例：{task_id: {case_id: [args...]}}。expect 一律由 v2 的 src 在 CPython 里算。
NEW = {
    # 1223 flatten_sum（args 树 D<=6 => 单个参数本身 D<=4）
    1223: {2: [[[1], [2]]],
           3: [[[[1]]]],
           5: [[1, [2], 3]],
           6: [[[-1], [-2]]]},
    # 1224 count_leaves
    1224: {2: [[[1], [2]]],
           4: [[[[1]]]],
           5: [[1, [2], 3]]},
    # 1225 max_depth
    1225: {6: [[1, [2], 3]]},
    # 1226 sum_by_depth
    1226: {2: [[1, [2], 3]],
           4: [[[[1]]]],
           5: [[[-1], [-2]]]},
    # 1323-1326 = 1223-1226 的同一批用例（S2-17 的实现），替换一模一样
    1323: {2: [[[1], [2]]],
           3: [[[[1]]]],
           5: [[1, [2], 3]],
           6: [[[-1], [-2]]]},
    1324: {2: [[[1], [2]]],
           4: [[[[1]]]],
           5: [[1, [2], 3]]},
    1325: {6: [[1, [2], 3]]},
    1326: {2: [[1, [2], 3]],
           4: [[[[1]]]],
           5: [[[-1], [-2]]]},
    # 1510 merge_intervals：板上 1 个区间就到底了（2 个区间 => 树深 7 => REJECTED）
    1510: {1: [[[1, 3]]],
           2: [[[2, 3]]],
           3: [[[4, 4]]],
           4: [[[1, 1]]],
           5: [[[3, 3]]],
           6: [[[10, 20]]]},
    # 1511 insert_interval：input 1 个区间、expect 2 个区间都还装得下
    1511: {1: [[[3, 6]], [2, 4]],
           2: [[[3, 6]], [1, 2]]},
    # 1512 interval_intersection
    1512: {0: [[[1, 10]], [[2, 5]]]},
    # 1513 total_covered：同上，只留 1 个区间
    1513: {2: [[[1, 5]]],
           3: [[[3, 4]]],
           4: [[[1, 6]]],
           5: [[[2, 4]]],
           6: [[[1, 2]]]},
    # 1518 spiral_order：1×N / N×1 还跑得动，N×M 不行
    1518: {4: [[[1, 2, 3, 4]]],
           5: [[[4], [3], [2], [1]]],
           6: [[[1, 2, 3, 4, 5]]]},
    # 1519 rotate90
    1519: {2: [[[1, 2]]],
           3: [[[1, 2, 3, 4]]],
           4: [[[1], [2], [3], [4]]],
           6: [[[1, 2, 3, 4, 5]]]},
    # 1520 count_islands
    1520: {3: [[[1, 0, 1]]],
           4: [[[1, 1, 1, 1]]],
           6: [[[1, 0, 0, 1, 1]]]},
    # 1521 transpose
    1521: {4: [[[1, 2, 3, 4]]],
           5: [[[5], [6], [7]]]},
}

COVERAGE_LOST = {
    1223: "元素最多嵌 4 层（spec 原话）在板上树深 >=8，测不了；v3 只留 2~3 层。",
    1224: "同上：3 层以上的嵌套计数测不了。",
    1225: "深度 3 的混合用例（[1,[2,[3]]]）树深 8 装不下；深度 3 只剩 [[[[]]]] 这种单链。",
    1226: "4 层嵌套的按层求和测不了。",
    1510: "多区间合并（重叠/相接/包含/未排序）全测不了：>=2 个区间树深就 7，v3 只剩空表和单区间。",
    1511: "一次吞掉多个区间的合并测不了；v3 只剩单区间插入/单区间合并。",
    1512: "多区间扫一遍的求交测不了；v3 只剩单区间对单区间。",
    1513: "多区间合并后的总长测不了；v3 只剩单区间。",
    1518: "多行矩阵的蛇形测不了；v3 只剩 1×N / N×1。",
    1519: "N×M 旋转测不了；v3 只剩 1×N / N×1。",
    1520: "多行矩阵的岛数测不了；v3 只剩 1 行。",
    1521: "N×M 转置测不了；v3 只剩 1×N / N×1。",
}


# 13xx 与 12xx 是同一道题的两份实现，丢的覆盖一样
for _t in (1223, 1224, 1225, 1226):
    COVERAGE_LOST[_t + 100] = COVERAGE_LOST[_t]


def set_of(tid):
    if 1200 < tid < 1300:
        return "S2-12"
    if 1300 < tid < 1400:
        return "S2-17"
    return "S2-19"


def load_v2(setname, tid):
    path = os.path.join(HERE, setname, "v2", "%d.json" % tid)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run_src(src, entry, args):
    ns = {}
    exec(compile(src, "<src>", "exec"), ns)  # 不碰板子，只在 CPython 里算 expect
    return ns[entry](*args)


def build(setname, tid):
    task = load_v2(setname, tid)
    newcases = []
    log = []
    for c in task["cases"]:
        args = NEW[tid].get(c["case_id"], c["args"])
        expect = json.loads(json.dumps(run_src(task["src"], task["entry"], args)))
        d = max(tree_depth(tuple(args)), tree_depth(expect))
        before_d = max(tree_depth(tuple(c["args"])), tree_depth(c["expect"]))
        assert d <= SAFE_DEPTH, (tid, c["case_id"], d, args, expect)
        assert value_limits(list(args) + [expect])["over"] == [], (tid, c["case_id"])
        newcases.append({"case_id": c["case_id"], "args": args, "expect": expect})
        if c["case_id"] in NEW[tid]:
            log.append({
                "task_id": tid,
                "set": setname,
                "case_id": c["case_id"],
                "file": "%s/v3/%d.json" % (setname, tid),
                "class": "PLATFORM",
                "before": {"args": c["args"], "expect": c["expect"], "tree_depth": before_d},
                "after": {"args": args, "expect": expect, "tree_depth": d},
                "why": "板上 tree_ok 解析树深上限 8：before 的 payload 深 %d（板回 REJECTED），after 深 %d。" % (before_d, d),
                "coverage_lost": COVERAGE_LOST[tid],
            })
    out = {"task_id": task["task_id"], "entry": task["entry"], "src": task["src"], "cases": newcases}
    return out, log


def run_tool(name, path):
    return subprocess.run([sys.executable, os.path.join(CODE, name), path],
                          capture_output=True, text=True)


def main():
    dry = "--dry" in sys.argv
    all_log = []
    report = []
    for tid in sorted(NEW):
        setname = set_of(tid)
        task, log = build(setname, tid)
        assert len(task["cases"]) == len(load_v2(setname, tid)["cases"])
        target_dir = os.path.join(HERE, setname, "v3")
        dst = os.path.join(target_dir, "%d.json" % tid)
        if not dry:
            os.makedirs(target_dir, exist_ok=True)
        else:
            dst = os.path.join(tempfile.mkdtemp(), "%d.json" % tid)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(task, f, ensure_ascii=False, indent=1)
            f.write("\n")
        chk = run_tool("task_check.py", dst)
        mod = run_tool("task_model.py", dst)
        chk_out = (chk.stdout + chk.stderr).strip()
        mod_rows = [json.loads(line) for line in mod.stdout.splitlines() if line.startswith("{")]
        assert chk.returncode == 0 and chk_out.startswith("OK"), (tid, chk_out)
        assert mod.returncode == 0, (tid, mod.stderr.strip())
        assert len(mod_rows) == len(task["cases"]), (tid, len(mod_rows))
        bad = [r for r in mod_rows if r.get("verdict") != "PASS"]
        assert not bad, (tid, bad)
        for row in log:
            row["checks"] = {"task_check": chk_out.splitlines()[0],
                             "task_model": "PASS %d/%d" % (len(mod_rows), len(task["cases"]))}
        all_log.extend(log)
        report.append("%s/v3/%d.json  %-14s | model PASS %d/%d"
                      % (setname, tid, chk_out.splitlines()[0], len(mod_rows), len(task["cases"])))
    print("\n".join(report))
    print("changed cases:", len(all_log))
    if not dry:
        with open(os.path.join(HERE, "S2-12", "fix-log.jsonl"), "w", encoding="utf-8") as f:
            for row in all_log:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        with open(os.path.join(HERE, "S2-19", "fix-log.jsonl"), "w", encoding="utf-8") as f:
            for row in all_log:
                if row["set"] == "S2-19":
                    f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        print("wrote S2-12/fix-log.jsonl (%d) and S2-19/fix-log.jsonl (%d)"
              % (len(all_log), sum(1 for r in all_log if r["set"] == "S2-19")))


if __name__ == "__main__":
    main()
