#!/usr/bin/python3
"""S2-28 report.py -- merge extract / check / judge into verdict.jsonl + numbers.

  verdict.jsonl  one line per extractable src:
                 {task_id, model, pid, k, aid, verdict, witness, ref_out,
                  cand_out, n_tried, note}
  report-data.json  counts + REJECT reason distribution + 10 DIFF samples
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load_jsonl(name):
    return [json.loads(l) for l in open(os.path.join(HERE, name)) if l.strip()]


def bucket(reason):
    r = reason
    if "'import' is banned" in r or r.startswith("src line") and "'from'" in r:
        return "import/class/getattr 等被封名字"
    if "float division" in r:
        return "'/' 浮点除法"
    if "float literal" in r:
        return "浮点字面量"
    if "first def in src" in r:
        return "entry 不是第一个 def"
    if "no 'def" in r:
        return "src 里没有 def <entry>"
    if "bytes, limit" in r:
        return "src 超过 1024 B"
    if r.startswith("cases"):
        return "cases 结构/取值超标"
    if r.startswith("task_id"):
        return "task_id 不合法"
    if r.startswith("entry: must be"):
        return "entry 不是合法标识符"
    if "not a Python identifier" in r:
        return "entry 不是合法标识符"
    if r.startswith("src: must be"):
        return "src 为空/不是字符串"
    if "unknown keys" in r:
        return "多了/少了键"
    if "nested deeper" in r:
        return "嵌套超过 4 层"
    if "duplicate" in r:
        return "case_id 重复"
    if "missing expect" in r:
        return "缺 expect"
    if "more than" in r or "limit" in r:
        return "值超出上限（长度/条数）"
    return "其他: " + reason[:60]


def main():
    ext = load_jsonl("extract.jsonl")
    maps = load_jsonl("map.jsonl")
    checks = {}
    for line in open(os.path.join(HERE, "check.txt"), encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        tid, rest = line.split(" ", 1)
        checks[int(tid)] = rest
    res = {}
    rdir = os.path.join(HERE, "res")
    if os.path.isdir(rdir):
        for f in os.listdir(rdir):
            if f.endswith(".json"):
                r = json.load(open(os.path.join(rdir, f)))
                res[r["aid"]] = r
    # judge 静态判掉的那批（INVALID / 静态 SUBSET 之外的）不进 runner，也就没有 res/<aid>.json，
    # 判定只在 judge 的 verdict 里；这里补读一份副本（judge.py 自己写 verdict.jsonl，
    # 本脚本随后会覆盖同名文件，所以 judge 跑完先 cp 成 judge-verdict.jsonl）。
    jv = {}
    jpath = os.path.join(HERE, "judge-verdict.jsonl")
    if os.path.exists(jpath):
        for line in open(jpath, encoding="utf-8"):
            if line.strip():
                j = json.loads(line)
                jv[j["aid"]] = j

    out = open(os.path.join(HERE, "verdict.jsonl"), "w", encoding="utf-8")
    by_model = {}
    rej_reason = {}
    diff_samples = []
    n_verdict = 0
    for m in maps:
        if m["kind"] != "model":
            continue
        stat = {"extract": m["extract"], "check": None, "verdict": None}
        bm = by_model.setdefault(m["model"], {"runs": 0, "EXTRACT_FAIL": 0, "OK": 0,
                                              "check_OK": 0, "check_REJECT": 0,
                                              "SAME": 0, "DIFF": 0, "SUBSET": 0,
                                              "INVALID": 0})
        bm["runs"] += 1
        if m["extract"] != "OK":
            bm["EXTRACT_FAIL"] += 1
            continue
        bm["OK"] += 1
        if m["task_id"] is None:
            continue
        chk = checks.get(m["task_id"], "")
        if chk.startswith("OK"):
            bm["check_OK"] += 1
        else:
            bm["check_REJECT"] += 1
            why = chk[len("REJECT "):] if chk.startswith("REJECT ") else chk
            for one in why.split("; "):
                b = bucket(one)
                rej_reason[b] = rej_reason.get(b, 0) + 1
        aid = "M%d" % m["task_id"]
        # judge 的 verdict 是最终判定（静态 SUBSET 的 res/*.json 还是跑出来的 SAME/DIFF），优先用它
        r = jv.get(aid) or res.get(aid)
        if r is None:
            continue
        v = r["verdict"]
        bm[v] = bm.get(v, 0) + 1
        rec = {"task_id": m["task_id"], "model": m["model"], "pid": m["pid"], "k": m["k"],
               "aid": aid, "verdict": v, "witness": r.get("witness"),
               "ref_out": r.get("ref_out"), "cand_out": r.get("cand_out"),
               "n_tried": r.get("n_tried"), "note": r.get("note")}
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        n_verdict += 1
        if v == "DIFF" and len(diff_samples) < 10:
            task = json.load(open(os.path.join(HERE, "in", "%d.json" % m["task_id"])))
            diff_samples.append({"task_id": m["task_id"], "model": m["model"],
                                 "pid": m["pid"], "k": m["k"], "entry": task["entry"],
                                 "src": task["src"], "witness": r.get("witness"),
                                 "ref_out": r.get("ref_out"), "cand_out": r.get("cand_out")})
    out.close()
    data = {"by_model": by_model, "reject_reason": rej_reason,
            "n_verdict": n_verdict, "diff_samples": diff_samples}
    json.dump(data, open(os.path.join(HERE, "report-data.json"), "w"),
              ensure_ascii=False, indent=1)
    print(json.dumps({"by_model": by_model, "reject_reason": rej_reason,
                      "n_verdict": n_verdict}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
