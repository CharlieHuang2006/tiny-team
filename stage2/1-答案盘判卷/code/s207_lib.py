"""s207_lib -- read the S2-07 records back off the card and check them against
the Mac's labels.

The claim S2-07 has to make is not "the board wrote something".  It is: for
every label the Mac produced, there is exactly one judgement record on the card,
it is the record the board said it wrote (same seq), and the three fields that
matter -- req, final, got_hash -- are byte-identical.  That is what this module
computes, and what `S2-07-chain-vs-jsonl.txt` prints.

Reading the card uses the S2-06 tools unchanged (`bb_fetch` repair-by-seq,
`bb_verify` chain check); nothing here re-invents the read path.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BB = os.path.abspath(os.path.join(HERE, "..", "..", "2-黑盒记录", "code"))
if BB not in sys.path:
    sys.path.insert(0, BB)

import bb_dump            # noqa: E402
import bb_fetch           # noqa: E402
import bb_model as M      # noqa: E402
import bb_verify          # noqa: E402
import judge_final_model as JF  # noqa: E402

COORD = "/dev/cu.usbserial-COORD"


class Chain:
    """One serial connection to the coordinator, opened only after the judge
    link is closed (one port, one owner).

    The pause is not cosmetic: closing a pyserial handle and reopening the same
    tty immediately made the first dump of the S2-07 smoke run come back with
    every record missing while the very same request worked seconds later.
    Draining what is still queued costs nothing and removes that race.
    """

    def __init__(self, port=COORD, settle=0.8):
        time.sleep(settle)
        self.link = bb_dump.Link(port)
        deadline = time.monotonic() + 0.3
        while time.monotonic() < deadline:
            self.link.read_lines()

    def close(self):
        try:
            os.close(self.link.fd)
        except Exception:
            pass

    def next_seq(self, timeout=4.0):
        return bb_dump.query_status(self.link, timeout=timeout)

    def fetch(self, frm, n, retry=True):
        res = bb_fetch.fetch(self.link, frm, n, quiet=True,
                             log=lambda *a: None)
        if retry and n > 0 and not res["records"]:
            # Nothing at all arrived: treat it as a wedged request, not as a
            # card with no records (the second attempt is the cheap test of
            # which one it was).
            time.sleep(1.0)
            res = bb_fetch.fetch(self.link, frm, n, quiet=True,
                                 log=lambda *a: None)
        return res


def records_of(res, frm):
    """{(seq) -> parsed record} for a fetch result, plus the verify verdict."""
    raws = res["records"]
    buf = b"".join(raws[s] for s in sorted(raws))
    recs, tail = M.parse_records(buf)
    ver = bb_verify.verify(buf, prev0=None, seq0=frm)
    return {r["seq"]: r for r in recs}, ver, tail


def jf_records(recs):
    """seq -> (req, record dict) for every JUDGEFINAL record."""
    out = {}
    for seq, r in recs.items():
        if r["src"] != M.SRC_JUDGEFINAL:
            continue
        out[seq] = (r, JF.parse_payload(r["payload"].decode("ascii")))
    return out


def crosscheck(labels, recs):
    """Compare every label with the chain.

    -> dict(rows, matched, no_record, wrong_seq, field_mismatch,
            unlogged, unlogged_with_record, details[list])
    """
    by_seq = jf_records(recs)
    by_req = {}
    for seq, (raw, rec) in by_seq.items():
        by_req.setdefault(rec["req"], []).append((seq, rec))
    res = dict(rows=len(labels), matched=0, no_record=0, wrong_seq=0,
               field_mismatch=0, unlogged=0, unlogged_with_record=0,
               details=[])
    for lab in labels:
        req = lab["req"]
        seq = lab.get("bb_seq")
        if seq is None:
            res["unlogged"] += 1
            if req in by_req:
                res["unlogged_with_record"] += 1
                res["details"].append("req %d labelled unlogged but card has seq %s"
                                      % (req, [s for s, _ in by_req[req]]))
            continue
        if seq not in by_seq:
            res["no_record"] += 1
            res["details"].append("req %d: bb_seq %d is not a JUDGEFINAL record"
                                  % (req, seq))
            continue
        _raw, rec = by_seq[seq]
        if rec["req"] != req:
            res["wrong_seq"] += 1
            res["details"].append("bb_seq %d holds req %d, label says %d"
                                  % (seq, rec["req"], req))
            continue
        got = rec["got_sha"].hex()
        want = lab.get("got_sha") or ""
        if (rec["final"] != lab["verdict"] or got != want or
                rec["task"] != lab["task"] or rec["case"] != lab["case"]):
            res["field_mismatch"] += 1
            res["details"].append(
                "req %d: card final=%s sha=%s task=%d case=%d, label final=%s "
                "sha=%s task=%d case=%d" % (req, rec["final"], got[:12],
                                            rec["task"], rec["case"],
                                            lab["verdict"], want[:12],
                                            lab["task"], lab["case"]))
            continue
        res["matched"] += 1
    return res


def count_src(recs):
    out = {}
    for r in recs.values():
        out[r["src"]] = out.get(r["src"], 0) + 1
    return out


def write_report(path, title, sections):
    with open(path, "w", encoding="utf-8") as f:
        f.write("# %s\n\n" % title)
        for head, body in sections:
            f.write("## %s\n" % head)
            if isinstance(body, str):
                f.write(body.rstrip("\n") + "\n\n")
            else:
                f.write(json.dumps(body, indent=1, sort_keys=True) + "\n\n")
    return path
