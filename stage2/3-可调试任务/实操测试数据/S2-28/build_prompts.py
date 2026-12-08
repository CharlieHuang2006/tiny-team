#!/usr/bin/python3
"""S2-28: build the 52 prompts (template + spec + visible cases), verbatim.

Writes prompt/P##.txt (one per problem, identical for all 4 runs) and a
manifest with the template sha256 so the prompt text can be re-derived.
"""
import hashlib
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.abspath(os.path.join(HERE, "..", "..", "code"))
ISO = "~/s2-iso"
IN = os.path.join(ISO, "S2-23", "in")
TEMPLATE = os.path.join(CODE, "prompt", "派活模板.md")

OUT = os.path.join(HERE, "prompt")

HEAD_SPEC = "\n=== 这道题的 spec ===\n"
HEAD_VIS = "\n=== 这道题的可见用例（visible.json）===\n"
TAIL = ("\n=== 现在轮到你 ===\n"
        "按上面的模板交一个任务 JSON：四个键 task_id、entry、src、cases，"
        "task_id 用 1。只输出这个 JSON 对象，不要解释，不要代码块围栏。\n")


def main():
    os.makedirs(OUT, exist_ok=True)
    tpl = open(TEMPLATE, encoding="utf-8").read()
    sha = hashlib.sha256(tpl.encode()).hexdigest()
    pids = sorted(d for d in os.listdir(IN) if d.startswith("P"))
    for pid in pids:
        d = os.path.join(IN, pid)
        spec = open(os.path.join(d, "spec.md"), encoding="utf-8").read()
        vis = open(os.path.join(d, "visible.json"), encoding="utf-8").read()
        text = tpl + HEAD_SPEC + spec + HEAD_VIS + vis + TAIL
        open(os.path.join(OUT, pid + ".txt"), "w", encoding="utf-8").write(text)
    open(os.path.join(HERE, "prompt.txt"), "w", encoding="utf-8").write(
        "# S2-28 提示文本存档说明\n\n"
        "每题一整段，逐字存于 `prompt/<P##>.txt`（同一题 4 份用同一段提示）。\n\n"
        "拼法 = `code/prompt/派活模板.md` 全文 + `" + HEAD_SPEC.strip() + "` + 该题 `spec.md`\n"
        "+ `" + HEAD_VIS.strip() + "` + 该题 `visible.json`\n"
        "+ 末尾固定一句：`" + TAIL.strip() + "`\n\n"
        "模板 sha256 = " + sha + "\n"
        "模板补丁来源 = S2-26（§2 三处）；题目来源 = " + IN + "/P01..P52（只给 spec.md + visible.json，不给 ref.py）\n"
        "生成器 = build_prompts.py（本目录，机械拼接，无改写）\n")
    print("prompts", len(pids), "template_sha256", sha)


if __name__ == "__main__":
    main()
