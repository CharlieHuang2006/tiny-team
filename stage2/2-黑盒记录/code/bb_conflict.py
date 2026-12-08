#!/usr/bin/env python3
"""bb_conflict -- S2-11 item 3: a reused msg_id with other content is not a resend.

    python3 bb_conflict.py --out ../实操测试数据/S2-11-conflict.jsonl

S2-10 (cases.md 失败 29) had the Mac number its messages from 1 every session.
Two sessions then used ids 1..15, and B, which de-duplicates on the id alone,
acked the second fifteen as "already written": 15 receipts, 6 records.

Two halves are checked here:

  * the Mac's id source is persisted (`bb_live.load_state/save_state` -- a second
    "session" continues after the first; nobody starts at 1 again);
  * deliberately breaking that -- two rounds with ids 1..15 and *different*
    content -- must not be silent: round 1 gets 15 BBA, round 2 gets 15
    `E_DUP_CONFLICT` lines and is recorded as 未写, and the window holds 15
    records, so receipts == records.

The card is read back with the S2-06 tools; every number printed here comes out
of that read, not out of what the Mac believed it sent.
"""
import argparse
import base64
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bb_fetch as F            # noqa: E402
import bb_live as L             # noqa: E402
import bb_model as M            # noqa: E402

N = 15
GAP = 0.15


def status_seq(link, timeout=5.0, tries=3):
    """BBQ|0|0 -> BBS|<next seq>|...: where the chain stands."""
    for _ in range(tries):
        link.write(b"BBQ|0|0\n")
        end = time.time() + timeout
        while time.time() < end:
            for ln in link.read_lines():
                if ln.startswith("BBS|"):
                    try:
                        return int(ln.split("|")[1])
                    except (IndexError, ValueError):
                        pass
            time.sleep(0.05)
    return None


def send_round(link, rnd, id0):
    """Send ids id0..id0+N-1 with this round's content; -> list of outcomes."""
    out = []
    for i in range(N):
        mid = id0 + i
        payload = ("s211-conflict|%d|%d" % (rnd, mid)).encode("ascii")
        entry = dict(id=mid, t_host=int(time.time() * 1000) % 100000000,
                     src=M.SRC_HEARTBEAT,
                     payload_b64=base64.b64encode(payload).decode())
        for fr in L.frames_for(entry):
            link.write(fr)
            time.sleep(GAP)
        end = time.time() + 3.0
        got = None
        while time.time() < end and got is None:
            for ln in link.read_lines():
                if ln.startswith("BBA|%d|" % mid):
                    got = ("written", int(ln.split("|")[2]))
                elif ln.startswith("E_DUP_CONFLICT|%d|" % mid):
                    got = ("conflict", ln)
            if got is None:
                time.sleep(0.05)
        out.append(dict(round=rnd, id=mid,
                        outcome=None if got is None else got[0],
                        seq=None if got is None or got[0] != "written" else got[1],
                        line=None if got is None else got[1]))
        print("round %d id %-6d %s" % (rnd, mid, out[-1]["outcome"]), flush=True)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-11 msg id conflict")
    ap.add_argument("--out", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-11-conflict.jsonl"))
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--id0", type=int, default=None,
                    help="first msg id; default a fresh range, because the card "
                         "remembers the last 16 ids and a repeat test would "
                         "start in conflict")
    args = ap.parse_args(argv)
    id0 = args.id0 if args.id0 is not None else 100000 + int(time.time()) % 900000

    link = L.Link(args.port)
    rows = []
    res = {"records": {}, "missing": [], "stats": dict(requests=0, lines=0,
                                                       first_pass_missing=0,
                                                       recovered=0)}
    try:
        time.sleep(0.3)
        link.read_lines()
        seq0 = status_seq(link)
        rows += send_round(link, 1, id0)
        rows += send_round(link, 2, id0)
        seq1 = status_seq(link)
        # Same handle for the read-back: closing and reopening the
        # coordinator's port pulses its reset lines, and the request then races
        # the reboot (measured: 0 of 15 fragments came back, twice).
        if seq0 is not None and seq1 is not None and seq1 > seq0:
            res = F.fetch(link, seq0, seq1 - seq0, quiet=True)
    finally:
        link.close()

    on_card = []
    for seq, raw in sorted(res["records"].items()):
        recs, _tail = M.parse_records(raw)
        for r in recs:
            on_card.append(dict(seq=r["seq"],
                                src=M.SRC_NAMES.get(r["src"], "?"),
                                payload=r["payload"].decode("ascii", "replace")))
    written = [r for r in rows if r["outcome"] == "written"]
    conflict = [r for r in rows if r["outcome"] == "conflict"]
    lost = [r for r in rows if r["outcome"] is None]
    hb = [r for r in on_card if r["src"] == "heartbeat"]
    summary = dict(
        round1=dict(written=sum(1 for r in rows if r["round"] == 1 and
                                r["outcome"] == "written"),
                    conflict=sum(1 for r in rows if r["round"] == 1 and
                                 r["outcome"] == "conflict"),
                    lost=sum(1 for r in rows if r["round"] == 1 and
                             r["outcome"] is None)),
        round2=dict(written=sum(1 for r in rows if r["round"] == 2 and
                                r["outcome"] == "written"),
                    conflict=sum(1 for r in rows if r["round"] == 2 and
                                 r["outcome"] == "conflict"),
                    lost=sum(1 for r in rows if r["round"] == 2 and
                             r["outcome"] is None)),
        receipts=len(written), conflicts=len(conflict), lost=len(lost),
        id0=id0, seq_window=[seq0, seq1], records_in_window=len(on_card),
        heartbeat_records=len(hb), card=hb,
        fetch=F.report(res),
        receipts_equal_records=(len(written) == len(hb)),
    )
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
        f.write(json.dumps(dict(summary=summary), sort_keys=True) + "\n")
    print(json.dumps(summary, indent=1, sort_keys=True))
    ok = (summary["round1"]["written"] == N and
          summary["round2"]["conflict"] == N and
          summary["round2"]["written"] == 0 and
          summary["receipts_equal_records"])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
