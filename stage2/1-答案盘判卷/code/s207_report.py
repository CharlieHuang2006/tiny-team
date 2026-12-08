"""s207_report -- turn the S2-07 run files into the one evidence sheet.

    python3 s207_report.py

Reads (all produced by s207_chain.py):
    ../实操测试数据/S2-07-chain.jsonl           the Mac's labels
    ../实操测试数据/S2-07-chain-summary.json    the counts + the chain read
    ../实操测试数据/S2-07-chain.chain.json      seq -> record payload
and writes ../实操测试数据/S2-07-chain-vs-jsonl.txt, one line per label, with
the jsonl line number, the label's three fields and the card's three fields.

Nothing is compared with a tolerance: req, final and got_hash must be the same
bytes, and the file says how many rows did not match.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "实操测试数据")
sys.path.insert(0, HERE)

import judge_final_model as JF  # noqa: E402


def main():
    labels = [json.loads(l) for l in
              open(os.path.join(DATA, "S2-07-chain.jsonl"), encoding="utf-8")]
    summ = json.load(open(os.path.join(DATA, "S2-07-chain-summary.json"),
                          encoding="utf-8"))
    chain = json.load(open(os.path.join(DATA, "S2-07-chain.chain.json"),
                           encoding="utf-8"))
    recs = {int(k): v for k, v in chain["records"].items()}

    out = []
    out.append("# S2-07 链上最终判定 vs Mac 标签 jsonl")
    out.append("#")
    out.append("# 运行区间 [%s, %s)，回读 %d 条记录（%s），缺 %d，链校验 %s"
               % (chain.get("seq0"), chain.get("seq1"),
                  summ["chain"]["fetched"],
                  json.dumps(summ["chain"]["by_src"], sort_keys=True),
                  summ["chain"]["missing"], summ["chain"]["chain_ok"]))
    out.append("# JUDGEFINAL 新增条数：%d；标签数：%d；按 req 一一对上：%d；"
               "缺 %d；多 %d；三字段不一致 %d"
               % (summ["chain"]["new_judgefinal"], len(labels),
                  summ["chain"]["crosscheck"]["matched"],
                  summ["chain"]["crosscheck"]["no_record"],
                  summ["chain"]["crosscheck"]["unlogged_with_record"],
                  summ["chain"]["crosscheck"]["field_mismatch"]))
    out.append("# 列：jsonl行 | req | 标签 final | 标签 got_hash | 卡上 seq | "
               "卡上 final | 卡上 got_hash | 结论")
    bad = 0
    for i, lab in enumerate(labels, 1):
        seq = lab["bb_seq"]
        payload = recs.get(seq)
        if payload is None:
            out.append("%4d | %d | %s | %s | %s | - | - | NO RECORD"
                       % (i, lab["req"], lab["verdict"], lab["got_sha"][:16], seq))
            bad += 1
            continue
        rec = JF.parse_payload(payload)
        ok = (rec["req"] == lab["req"] and rec["final"] == lab["verdict"] and
              rec["got_sha"].hex() == lab["got_sha"])
        bad += 0 if ok else 1
        out.append("%4d | %d | %s | %s | %d | %s | %s | %s"
                   % (i, lab["req"], lab["verdict"], lab["got_sha"][:16], seq,
                      rec["final"], rec["got_sha"].hex()[:16],
                      "一致" if ok else "不一致"))

    out.append("")
    out.append("# 代价（同一次运行，150 行）：")
    out.append("#   单题往返（Mac 发出 → 收到最终判定）：中位 %s ms / p95 %s ms"
               % (summ["t_reply_ms"]["median"], summ["t_reply_ms"]["p95"]))
    out.append("#   带回执的单题往返（Mac 发出 → 收到 bb_seq）：中位 %s ms / p95 %s ms"
               % (summ["t_receipt_ms"]["median"], summ["t_receipt_ms"]["p95"]))
    out.append("#   全题库总耗时 %s s（%s ms/行，%d 行）"
               % (summ["seconds"], summ["per_row_ms"], summ["rows"]))
    out.append("#   行数：标签 %d，链上新增记录 %d（MINIREPLY %d + JUDGEFINAL %d）"
               % (len(labels), summ["chain"]["records"],
                  summ["chain"]["by_src"].get("2", 0),
                  summ["chain"]["by_src"].get("4", 0)))
    out.append("# 不一致行数：%d" % bad)
    path = os.path.join(DATA, "S2-07-chain-vs-jsonl.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")
    print("wrote %s (%d labels, %d mismatched)" % (path, len(labels), bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
