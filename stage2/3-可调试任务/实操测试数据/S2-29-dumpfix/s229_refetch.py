#!/usr/bin/env python3
"""s229_refetch -- re-read a seq range from the card, with patience.

Why this exists (S2-29, 2026-11-30): the tail --all pass of bb_dump returned
516 seqs as "no fragment arrived", yet a single manual `BBQ|<seq>|1` is
answered in ~2.1 s.  bb_dump asks every 0.13 s and builds a fresh Assembler
per chunk, so a reply that lands after its own chunk's fetch is filed under a
seq the next fetch does not report -- the record is dropped, retried, dropped
again.  This asks less often, waits longer, and keeps one assembler per chunk.

    python3 s229_refetch.py --from 17940 --n 24 --out /tmp/x.dump
"""
import argparse
import os
import sys
import time

sys.path.insert(0, "~/.cline/data/workspaces/chat/learning-loop/mini-team/Project Stage 2/2-黑盒记录/code")
import bb_dump as D  # noqa: E402
import bb_fetch as F  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--from", dest="frm", type=int, required=True)
    ap.add_argument("--n", type=int, required=True)
    ap.add_argument("--chunk", type=int, default=8)
    ap.add_argument("--gap", type=float, default=1.0)
    ap.add_argument("--timeout", type=float, default=25.0)
    ap.add_argument("--tries", type=int, default=4)
    ap.add_argument("--idle", type=float, default=8.0,
                    help="seconds of silence that end a request (bb_fetch's "
                         "own 1.0 s is shorter than the card's reply delay)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    # bb_fetch ends a request after IDLE_S=1.0 s of silence, but the card
    # answers a BBQ about 2 s after it arrives (it serves requests on its own
    # tick).  Raising the module constant keeps every late fragment inside the
    # request it belongs to; the tool file itself is not modified.
    F.IDLE_S = args.idle

    link = D.Link(args.port, 115200)
    t0 = time.monotonic()
    records, missing, reasons = {}, [], {}
    try:
        a = args.frm
        while a < args.frm + args.n:
            b = min(a + args.chunk, args.frm + args.n)
            res = F.fetch(link, a, b - a, tries=args.tries, gap=args.gap,
                          timeout=args.timeout, quiet=True)
            records.update(res["records"])
            missing.extend(res["missing"])
            reasons.update(res["reasons"])
            print("# %6.1f s  seq %d..%d: %d/%d, requests %d"
                  % (time.monotonic() - t0, a, b - 1, len(res["records"]),
                     b - a, res["stats"]["requests"]), flush=True)
            a = b
    finally:
        link.close()

    F.emit_dump(args.out, records)
    print("# wrote %s: %d records in %.1f s"
          % (args.out, len(records), time.monotonic() - t0))
    print("# missing %d" % len(missing))
    if missing:
        print("# MISSING: %s" % ", ".join(str(s) for s in missing[:40]))
        for s in missing[:5]:
            print("#   seq %d: %s" % (s, reasons.get(s)))
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
