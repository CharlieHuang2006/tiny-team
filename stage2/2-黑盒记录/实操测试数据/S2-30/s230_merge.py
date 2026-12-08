#!/usr/bin/env python3
"""S2-30: merge the full-card dump pieces into one image, by seq, explicitly.

Same shape as S2-29's ``s229_merge.py`` (S2-27 §6.1): the inputs are named on
the command line and never globbed -- a glob of ``S2-30-fullcard-*.dump`` sorts
as 0, 12000, 4000, 8000 and silently breaks the chain.  A seq that appears twice
may only be kept if both copies are byte-identical; otherwise this exits 2
instead of guessing.
"""
import sys

CODE = ("~/.cline/data/workspaces/chat/learning-loop/"
        "mini-team/Project Stage 2/2-黑盒记录/code")
sys.path.insert(0, CODE)

import bb_fetch as F      # noqa: E402


def main(argv):
    if len(argv) < 2:
        raise SystemExit("usage: s230_merge.py OUT DUMP...")
    out, inputs = argv[0], argv[1:]
    asm = F.Assembler()
    dup_same = dup_diff = 0
    lines = 0
    for path in inputs:
        n_here = 0
        with open(path, encoding="ascii") as f:
            for line in f:
                if not line.startswith("BBD|"):
                    continue
                lines += 1
                n_here += 1
                seq = int(line.split("|")[1])
                before, _ = asm.raw(seq)
                asm.feed(line)
                after, _ = asm.raw(seq)
                if before is not None and after is not None:
                    if before == after:
                        dup_same += 1
                    else:
                        dup_diff += 1
                        print("DUP DIFFERS seq %d in %s" % (seq, path),
                              file=sys.stderr)
        print("# %-30s %6d fragment lines" % (path.rsplit("/", 1)[-1], n_here))

    records, broken = {}, {}
    for seq in asm.count:
        raw, why = asm.raw(seq)
        if raw is None:
            broken[seq] = why
        else:
            records[seq] = raw
    F.emit_dump(out, records)
    lo, hi = min(records), max(records)
    holes = [s for s in range(lo, hi + 1) if s not in records]
    print("# fragment lines %d, records %d, range %d..%d"
          % (lines, len(records), lo, hi))
    print("# duplicates identical %d, differing %d" % (dup_same, dup_diff))
    print("# incomplete/invalid %d, holes %d" % (len(broken), len(holes)))
    if holes:
        print("# first holes %s" % holes[:20])
    for seq in sorted(broken)[:5]:
        print("# seq %d: %s" % (seq, broken[seq]))
    return 2 if (dup_diff or holes or broken) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
