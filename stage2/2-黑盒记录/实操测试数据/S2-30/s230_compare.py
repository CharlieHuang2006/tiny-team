#!/usr/bin/env python3
"""S2-30: compare a dump against S2-29's merged full-card dump, record by record.

    python3 s230_compare.py NEW.dump OLD.dump FROM TO

Prints how many seqs in [FROM, TO] are byte-identical, and the first seq that
is not.  Nothing is written; a seq missing from either side is reported as
such rather than counted as equal.
"""
import sys

sys.path.insert(0, "~/.cline/data/workspaces/chat/learning-loop/mini-team/Project Stage 2/2-黑盒记录/code")
import bb_model as M      # noqa: E402
import bb_verify as V     # noqa: E402


def load(path):
    recs, tail = M.parse_records(V.load_dump(path))
    if tail is not None:
        raise SystemExit("%s: structure %s" % (path, tail["why"]))
    return {r["seq"]: r["raw"] for r in recs}


def main(argv):
    new, old, frm, to = argv[0], argv[1], int(argv[2]), int(argv[3])
    a, b = load(new), load(old)
    same = diff = gone = 0
    first_bad = None
    for seq in range(frm, to + 1):
        if seq not in a or seq not in b:
            gone += 1
            first_bad = first_bad if first_bad is not None else (seq, "missing")
            continue
        if a[seq] == b[seq]:
            same += 1
        else:
            diff += 1
            if first_bad is None:
                first_bad = (seq, "bytes differ")
    print("# %s vs %s over seq %d..%d" % (new.rsplit("/", 1)[-1],
                                          old.rsplit("/", 1)[-1], frm, to))
    print("# identical %d, differ %d, missing on one side %d, total %d"
          % (same, diff, gone, to - frm + 1))
    if first_bad:
        print("# first difference: seq %d (%s)" % first_bad)
    return 0 if (diff == 0 and gone == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
