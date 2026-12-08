#!/usr/bin/env python3
"""bb_crosscheck -- compare a 30-minute live run on the card with the file it was fed.

The S2-03 run's own output files (`S2-03-live.txt`, `S2-03-live.dump`) do not
exist any more, and S2-06 is not allowed to invent them.  What does exist is the
forwarder's state file: it says which msg_ids were sent and how many bytes of
the heartbeat file had been consumed.  Those two facts are enough to rebuild
the *sending list* exactly -- and the state file carries the SHA-256 of those
consumed bytes, so "rebuilt" can be checked rather than trusted.

Then the card side: every heartbeat line in that window must appear exactly
once, with payload byte-identical to the line in ``00-状态/心跳.md``.

    python3 bb_crosscheck.py --dump ../实操测试数据/S2-06-card-full.dump \
        --state ../实操测试数据/S2-03-live-state.gary-copy.json \
        --heartbeat ../../../../00-状态/心跳.md \
        --out ../实操测试数据/S2-06-live-crosscheck.txt
"""
import argparse
import collections
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bb_model as M      # noqa: E402
import bb_verify as V     # noqa: E402

ID_BASE = 2_000_000_001   # bb_live starts msg ids here


def sending_list(state_path, hb_path):
    st = json.load(open(state_path, "r", encoding="utf-8"))
    data = open(hb_path, "rb").read()
    consumed = int(st["consumed"])
    if consumed > len(data):
        raise SystemExit("heartbeat is %d B but the state consumed %d B"
                         % (len(data), consumed))
    got = hashlib.sha256(data[:consumed]).hexdigest()
    if got != st["prefix_sha256"]:
        raise SystemExit("heartbeat's first %d bytes changed (sha %s, state %s)"
                         % (consumed, got[:12], st["prefix_sha256"][:12]))
    sent = int(st["next_msg_id"]) - ID_BASE
    lines, byte_off = [], []
    prefix = data[:consumed]
    pos = 0
    chunks = prefix.split(b"\n")
    # bb_live only ever consumes complete lines (it cuts at the last newline),
    # so a prefix that ends mid-line has a tail that was never sent.
    if prefix and not prefix.endswith(b"\n"):
        chunks = chunks[:-1]
    for line in chunks:
        if line.strip():            # bb_live skips blank lines
            lines.append(line)
            byte_off.append(pos)
        pos += len(line) + 1
    return st, sent, lines, byte_off, consumed


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--heartbeat", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    st, sent, lines, byte_off, consumed = sending_list(args.state,
                                                       args.heartbeat)
    print("state: next_msg_id=%s, %d B of heartbeat consumed (prefix sha ok)"
          % (st["next_msg_id"], consumed))

    raw = V.load_dump(args.dump)
    recs, tail = M.parse_records(raw)
    print("card: %d records, tail=%s" % (len(recs), tail))
    hb = [(i, r) for i, r in enumerate(recs)
          if r["kind"] == M.KIND_LINE and r["src"] == M.SRC_HEARTBEAT]
    hb_payload = [r["payload"] for _, r in hb]

    out = ["# S2-06 30-minute window cross-check",
           "# state : %s" % os.path.basename(args.state),
           "# dump  : %s" % os.path.basename(args.dump),
           "# consumed prefix: %d complete non-blank lines (%d B, sha matches the "
           "state's prefix_sha256)" % (len(lines), consumed),
           "# note  : the state stores the next msg id but not the id it started "
           "from, and msg ids are not part of a record; the card side decides.",
           "# card  : %d records; %d of them are heartbeat lines"
           % (len(recs), len(hb))]

    # The same lines were fed more than once in S2-03 (earlier, failed runs
    # restarted from offset 0), so the first match is not necessarily the run
    # this state file belongs to: take the longest contiguous run instead.
    best = (0, None)
    starts = [j for j, p in enumerate(hb_payload) if p == lines[0]]
    for cand in starts:
        k = 0
        while (k < len(lines) and cand + k < len(hb)
               and hb_payload[cand + k] == lines[k]):
            k += 1
        if k > best[0]:
            best = (k, cand)
    matched, j0 = best
    if j0 is None:
        out.append("# RESULT: FAIL - the window's first line is not on the card")
        open(args.out, "w", encoding="utf-8").write("\n".join(out) + "\n")
        return 1
    end = hb[j0 + matched - 1][0] if matched else None
    first_bad = None if matched == len(lines) else (matched, hb[j0 + matched][0]
                                                    if j0 + matched < len(hb)
                                                    else None)

    window = [r for _, r in hb[j0:j0 + matched]]
    counts = collections.Counter(r["payload"] for r in window)
    dupes = [(p, c) for p, c in counts.items() if c > 1]

    out.append("# window: card seq %d..%d (%d heartbeat lines expected)"
               % (window[0]["seq"] if window else -1,
                  window[-1]["seq"] if window else -1, len(lines)))
    out.append("# lines %d / card hit %d / missing %d / duplicated payloads %d / "
               "mismatch %s"
               % (len(lines), matched, len(lines) - matched, len(dupes),
                  "none" if first_bad is None else "at line %d" % (first_bad[0] + 1)))
    for p, c in dupes[:5]:
        out.append("#   duplicate x%d: %s" % (c, p[:90].decode("utf-8", "replace")))
    if first_bad:
        k, seq = first_bad
        got = hb_payload[j0 + k] if j0 + k < len(hb_payload) else b""
        out.append("#   line %d (card seq %s): expected %r, card has %r"
                   % (k + 1, seq, lines[k][:70], got[:70]))

    data = open(args.heartbeat, "rb").read()
    for k in (0, len(lines) // 2, len(lines) - 1):
        if 0 <= k < matched:
            hb_line = data[:byte_off[k]].count(b"\n") + 1
            out.append("#   line %d (心跳.md:%d) -> card seq %d: %s"
                       % (k + 1, hb_line, hb[j0 + k][0],
                          lines[k][:70].decode("utf-8", "replace")))

    ok = matched == len(lines) and not dupes and first_bad is None
    out.append("# RESULT: %s" % ("PASS" if ok else "FAIL"))
    text = "\n".join(out) + "\n"
    open(args.out, "w", encoding="utf-8").write(text)
    print(text)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
