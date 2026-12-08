#!/usr/bin/env python3
"""bb_live_check -- close out a live run: verify the window, count, dedupe.

The live forwarder knows how many messages it sent (its state file).  This tool
asks the board for the end of the chain, dumps the tail that the run produced,
verifies it, and checks that every recorded line appears exactly once.

    python3 bb_live_check.py --state /tmp/bb_live5.json \
        --out ../实操测试数据/S2-03-live.txt --dump ../实操测试数据/S2-03-live.dump
"""
import argparse
import base64
import collections
import hashlib
import json
import time

import bb_live
import bb_model as M
import bb_run_vectors as R
import bb_verify as V


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--state", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dump", required=True)
    args = ap.parse_args(argv)

    st = json.load(open(args.state))
    sent = int(st["next_msg_id"]) - 2_000_000_001       # ids started at 2e9+1
    pending = len(st.get("pending", []))

    link = bb_live.Link(args.port)
    try:
        seq_end = None
        for _ in range(8):
            seq_end = R.query_status(link)
            if seq_end:
                break
        if not seq_end:
            raise SystemExit("no BBS reply: is the coordinator reading?")
        window = sent + 12                      # + boot records and slack
        start = max(0, seq_end - window)
        # Batches of eight: a 350-record dump is ~1000 broadcast lines, and at
        # that size the loss is so high that every record needs its own retry.
        # Small batches keep each request inside one or two losses.
        got = {}
        b0 = start
        while b0 < seq_end:
            n = min(8, seq_end - b0)
            got.update(R.dump_exact(link, b0, n, tries=4))
            b0 += n
    finally:
        link.close()

    raw = R.join_records(got, start, seq_end - start)
    with open(args.dump, "w", encoding="ascii") as f:
        for s in sorted(got):
            for i in sorted(got[s]):
                chunk, n = got[s][i]
                f.write("BBD|%d|%d|%d|%s\n"
                        % (s, i, n, base64.b64encode(chunk).decode("ascii")))

    recs, tail = M.parse_records(raw)
    res = V.verify(raw, prev0=None, seq0=start)
    lines = [r for r in recs if r["kind"] == M.KIND_LINE]
    boots = [r for r in recs if r["kind"] == M.KIND_BOOT]
    counts = collections.Counter(r["sha"].hex() for r in lines)
    dup = sum(1 for n in counts.values() if n > 1)
    dup_records = sum(n - 1 for n in counts.values() if n > 1)

    out = ["# S2-03 live run check, %s" % time.strftime("%Y-%m-%d %H:%M"),
           "# messages the forwarder sent: %d (unacked at exit: %d)" % (sent, pending),
           "# window dumped: seq %d..%d (%d records)" % (start, seq_end - 1, len(recs)),
           "# chain: ok=%s head=%s tail=%s" % (res["ok"], res["head"][:16], tail),
           "# line records in window: %d" % len(lines),
           "# distinct payloads: %d   payloads recorded twice: %d (extra records: %d)"
           % (len(counts), dup, dup_records),
           "# boot records in window: %d" % len(boots)]
    if res["first_break"]:
        out.append("# first break: %r" % (res["first_break"],))
    text = "\n".join(out) + "\n"
    open(args.out, "w").write(text)
    print(text)
    return 0 if (res["ok"] and dup == 0 and len(lines) >= sent) else 1


if __name__ == "__main__":
    raise SystemExit(main())
