#!/usr/bin/env python3
"""s211_judgesmoke -- the judging smoke every later ticket runs.

    python3 s211_judgesmoke.py --out ../实操测试数据/S2-11-judgesmoke.json

1. ensure_bank(): the boards must hold the 50-entry answer bank
   (sha256 6612d42c...), not a one-entry vector library.  If they do not, the
   bank is uploaded and synced, and the repair is recorded (`uploaded: true`).
2. judge_smoke(): the reference solution must PASS and a wrong solution must
   not, on one row.

Exit code 0 only when both hold.  A run that cannot prove its library refuses
to judge instead of producing a verdict (S2-11 item 1).
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import judge_serial as S            # noqa: E402
import s211_bank_guard as G         # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-11 judge smoke")
    ap.add_argument("--out", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-11-judgesmoke.json"))
    ap.add_argument("--bank", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-04-bank", "ans.bin"))
    ap.add_argument("--port", default=S.PORTS["coord"])
    ap.add_argument("--req0", type=int, default=6300)
    args = ap.parse_args(argv)

    lib = open(args.bank, "rb").read()
    with S.Link(args.port) as link:
        link.drain(0.5)
        res = G.judge_smoke(link, lib, HERE, req0=args.req0)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, sort_keys=True)
    print(json.dumps(res, indent=1, sort_keys=True))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
