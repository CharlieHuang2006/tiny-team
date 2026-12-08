#!/usr/bin/env python3
"""T-17: line up the real-board cells with T-04's ideal and measured profiles.

Reads only raw/*.json and prints one line per (scenario, encoding, policy);
the report quotes this output, so no number is retyped by hand.

    python3 tools/t17_compare.py            # print the table
    python3 tools/t17_compare.py --json     # machine-readable rows
"""
import argparse
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(os.path.dirname(HERE), "raw")


def load(name):
    path = os.path.join(RAW, name)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    t17 = load("T-17-summary.json")
    # accept_k rows live in the default T-04 summary, strict rows in -strict.
    tables = {"strict": load("T-04-summary-strict.json"),
              "accept_k": load("T-04-summary.json")}
    ideal, meas = {}, {}
    for pol, tab in tables.items():
        for c in tab["cells"]:
            key = (c["scenario"], c["encoding"], pol)
            (ideal if c["profile"] == "ideal" else meas)[key] = c

    rows = []
    for c in t17["cells"]:
        key = (c["scenario"], c["encoding"], c["policy"])
        i, m = ideal.get(key), meas.get(key)
        rows.append({
            "scenario": c["scenario"], "encoding": c["encoding"], "policy": c["policy"],
            "real_decoded": c["decoded_ok"], "real_false_accept": c["false_accept"],
            "real_ok": c["rows_ok"], "real_t_k_s": c["t_k_median_s"],
            "ideal_decoded": i["restored_bit_exact"] if i else None,
            "ideal_false_accept": i["false_accept"] if i else None,
            "ideal_ok": i["ok_runs"] if i else None,
            "measured_decoded": m["restored_bit_exact"] if m else None,
            "measured_ok": m["ok_runs"] if m else None,
            "diff_ideal": (c["decoded_ok"] - i["restored_bit_exact"]) if i else None,
        })
    if args.json:
        print(json.dumps({"rows": rows, "f9": t17["f9"], "p1": t17["p1"]},
                         ensure_ascii=False, indent=1, sort_keys=True))
        return 0
    print("sc   enc         policy    | real dec/fa/ok | ideal dec/fa/ok | measured dec/ok | diff")
    for r in rows:
        def fmt(v):
            return "-" if v is None else "%2d" % v
        diff = "-" if r["diff_ideal"] is None else "%+d" % r["diff_ideal"]
        print("%-4s %-11s %-9s | %s/%s/%s | %s/%s/%s | %s/%s | %s"
              % (r["scenario"], r["encoding"], r["policy"],
                 fmt(r["real_decoded"]), fmt(r["real_false_accept"]), fmt(r["real_ok"]),
                 fmt(r["ideal_decoded"]), fmt(r["ideal_false_accept"]), fmt(r["ideal_ok"]),
                 fmt(r["measured_decoded"]), fmt(r["measured_ok"]), diff))
    print()
    print("F9 rows:", json.dumps(t17["f9"], ensure_ascii=False))
    print("P1 rows:", json.dumps([{k: p[k] for k in ("child", "runs", "decoded_ok",
                                                    "false_accept", "recovered_median_s")}
                                  for p in t17["p1"]], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
