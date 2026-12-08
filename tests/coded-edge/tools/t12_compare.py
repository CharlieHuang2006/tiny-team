"""T-12: old T-04 matrix vs the -v2 rerun (strict default, 7/30 window)."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "..", "raw")

FILES = {
    "old_acceptk": "T-04-summary.json",
    "old_strict": "T-04-summary-strict.json",
    "new_strict_v2": "T-04-summary-strict-v2.json",
    "new_acceptk_v2": "T-04-summary-v2.json",
}


def load(name):
    with open(os.path.join(RAW, name), encoding="utf-8") as fh:
        doc = json.load(fh)
    cells = {}
    for c in doc["cells"]:
        cells[(c["scenario"], c["encoding"], c["profile"])] = c
    return doc, cells


def totals(cells, profile):
    rows = [c for c in cells.values() if c["profile"] == profile]
    return {
        "runs": sum(c["runs"] for c in rows),
        "restored": sum(c["restored_bit_exact"] for c in rows),
        "false_accept": sum(c["false_accept"] for c in rows),
        "refused_short": sum(c["refused_short"] for c in rows),
        "refused_unverified": sum(c["refused_unverified"] for c in rows),
        "refused_inconsistent": sum(c["refused_inconsistent"] for c in rows),
        "located": sum(c["located"] for c in rows),
    }


def main():
    docs = {}
    for key, name in FILES.items():
        doc, cells = load(name)
        docs[key] = (doc, cells)
        for prof in ("ideal", "measured"):
            print(key, FILES[key], prof, json.dumps(totals(cells, prof), sort_keys=True),
                  "policy=%s" % doc["policy"], "n_cells=%d" % len(cells))
    print("")
    keys = sorted(docs["new_strict_v2"][1])
    for key in keys:
        cells = []
        for name in ("old_acceptk", "new_acceptk_v2", "old_strict", "new_strict_v2"):
            c = docs[name][1].get(key)
            cells.append("-" if c is None else "%d/%d fa=%d ru=%d" % (
                c["restored_bit_exact"], c["runs"], c["false_accept"],
                c["refused_unverified"]))
        print("| %-4s | %-11s | %-8s | %s |" % (key[0], key[1], key[2],
                                                " | ".join(cells)))


if __name__ == "__main__":
    main()
