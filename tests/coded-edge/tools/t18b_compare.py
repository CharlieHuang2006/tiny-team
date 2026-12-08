#!/usr/bin/env python3
"""T-18b: T-17's F2-F5 cells vs the same cells re-run with child consoles on.

    python3 tools/t18b_compare.py           # table
    python3 tools/t18b_compare.py --json    # rows
"""
import argparse
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(os.path.dirname(HERE), "raw")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", default="T-17-summary.json")
    ap.add_argument("--b", default="T-18b-summary.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    a = json.load(open(os.path.join(RAW, args.a), encoding="utf-8"))
    b = json.load(open(os.path.join(RAW, args.b), encoding="utf-8"))
    A = {(c["scenario"], c["encoding"], c["policy"]): c for c in a["cells"]}
    rows = []
    for c in b["cells"]:
        k = (c["scenario"], c["encoding"], c["policy"])
        p = A.get(k)
        rows.append({
            "scenario": c["scenario"], "encoding": c["encoding"], "policy": c["policy"],
            "t17_decoded": p["decoded_ok"] if p else None,
            "t17_false_accept": p["false_accept"] if p else None,
            "t18b_decoded": c["decoded_ok"], "t18b_false_accept": c["false_accept"],
            "t18b_ok": c["rows_ok"], "t17_ok": p["rows_ok"] if p else None,
            "diff_decoded": (c["decoded_ok"] - p["decoded_ok"]) if p else None,
        })
    if args.json:
        print(json.dumps({"rows": rows, "children": b.get("children")},
                         ensure_ascii=False, indent=1, sort_keys=True))
        return 0
    print("sc  enc          policy   | T-17 dec/fa/ok | T-18b dec/fa/ok | diff")
    for r in rows:
        print("%-3s %-12s %-8s | %2d/%d/%2d | %2d/%d/%2d | %+d"
              % (r["scenario"], r["encoding"], r["policy"],
                 r["t17_decoded"], r["t17_false_accept"], r["t17_ok"],
                 r["t18b_decoded"], r["t18b_false_accept"], r["t18b_ok"],
                 r["diff_decoded"]))
    print()
    for tag, ch in (b.get("children") or {}).items():
        print("child %s: boot_markers=%d after_start=%s file=%s"
              % (tag, ch["boot_markers"], ch["after_start"], ch["file"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
