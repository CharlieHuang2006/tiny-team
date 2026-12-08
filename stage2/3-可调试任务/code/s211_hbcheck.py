#!/usr/bin/env python3
"""s211_hbcheck -- S2-11 regression: every heartbeat the Mac was *told* was
written must be on the card, byte for byte.

    python3 s211_hbcheck.py --hb ../实操测试数据/S2-11-live-heartbeat.jsonl \\
        --out ../实操测试数据/S2-11-hbcheck.txt

`s210_live --heartbeat-every N` sends bb_live-shaped heartbeats through the same
card lane and records the ack (BBA|id|seq) each one got.  The ack is a claim; the
dump is the fact.  This compares them and prints the two counts -- "all acked"
and "all present" are different statements, and S2-10's failure mode was the
first without the second.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# The black-box tools live with their own subproject; reuse them rather than
# copying the fragment assembler into a second place.
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "2-黑盒记录",
                                               "code")))

import bb_fetch as F            # noqa: E402
import bb_live as L             # noqa: E402
import bb_model as M            # noqa: E402

COORD = "/dev/cu.usbserial-COORD"


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-11 heartbeat check")
    ap.add_argument("--hb", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-11-live-heartbeat.jsonl"))
    ap.add_argument("--out", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-11-hbcheck.txt"))
    ap.add_argument("--port", default=COORD)
    args = ap.parse_args(argv)

    rows = [json.loads(l) for l in open(args.hb, encoding="utf-8") if l.strip()]
    seqs = sorted({int(r["ack"].split("|")[2]) for r in rows if r.get("acked")})
    link = L.Link(args.port)
    try:
        import time
        time.sleep(0.3)
        link.read_lines()
        res = F.fetch(link, seqs[0], seqs[-1] - seqs[0] + 1, quiet=True)
    finally:
        link.close()

    on_card = {}
    for seq, raw in res["records"].items():
        recs, _tail = M.parse_records(raw)
        for r in recs:
            on_card[r["seq"]] = r["payload"].decode("ascii", "replace")
    missing = []
    lines = ["# heartbeat -> card (S2-11)", F.report(res)]
    for r in rows:
        seq = int(r["ack"].split("|")[2]) if r.get("acked") else None
        want = r["payload"]
        got = on_card.get(seq)
        ok = got == want
        if not ok:
            missing.append(dict(msg=r["msg"], seq=seq, want=want, got=got))
        lines.append("%s msg %-9s seq %-6s %s" % (
            "ok  " if ok else "MISS", r["msg"], seq,
            want if ok else "want %r got %r" % (want, got)))
    head = ("acked %d/%d, on card %d, missing %d"
            % (sum(1 for r in rows if r.get("acked")), len(rows),
               len(rows) - len(missing), len(missing)))
    lines.insert(1, head)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(head)
    return 0 if not missing else 1


if __name__ == "__main__":
    raise SystemExit(main())
