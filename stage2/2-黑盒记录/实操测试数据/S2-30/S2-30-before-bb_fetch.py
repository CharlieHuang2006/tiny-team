"""bb_fetch -- get a range of records off the card, and prove it is all of them.

Wire (unchanged from S2-03; the card format is not touched):

    out  BBQ|<from>|<n>                     ask for n records starting at from
    in   BBD|<seq>|<i>|<n>|<b64>            one fragment of one record
         BBX|<from>|<sent>                  the board finished that request

Every ``BBD`` line is an ESP-NOW unicast, and the coordinator prints about 60
lines a second on a 115200 console while a 353-record dump is ~1000 lines, so
the first pass arrives full of holes: S2-03 could only verify the last ten
records.  Reading is idempotent per seq, so the holes are asked for again *by
seq* -- the board's ``BBQ|<seq>|1`` already fetches exactly one record -- and
every record is judged on its own bytes (magic, length, CRC32 over
header[0..104)+payload, SHA-256(payload)) before it is accepted.

The run ends in one of two states, and nothing in between:
  * every seq in the range is present and verified, or
  * ``missing`` names the seqs that are still not there, with the reason.

``MAX_TRIES`` is a hard cap: a seq that survives that many requests is
reported, never skipped silently.
"""
import base64
import binascii
import hashlib
import os
import sys
import time

import bb_model as M

MAX_TRIES = 8          # requests per seq, then that seq is reported
REQ_GAP_S = 0.13       # 8 requests/s: the coordinator's forwarding budget
BATCH = 32             # consecutive holes per request
CHUNK = M.CHUNK        # 128 payload bytes per BBD line, same as the board
IDLE_S = 1.0           # silence after a fragment also ends a request


class Assembler:
    """BBD fragments -> whole records, one seq at a time."""

    def __init__(self):
        self.parts = {}      # seq -> {i: bytes}
        self.count = {}      # seq -> n (fragments in the record)
        self.bad = {}        # seq -> why the fragments cannot be one record

    def feed(self, line):
        # The console is in text mode, so a line read off the wire ends with
        # "\r": strict base64 must not see it (S2-06 lost a whole dump to this).
        line = line.rstrip("\r\n")
        parts = line.split("|")
        if len(parts) != 5 or parts[0] != "BBD":
            return False
        try:
            seq, i, n = int(parts[1]), int(parts[2]), int(parts[3])
            blob = base64.b64decode(parts[4], validate=True)
        except (ValueError, binascii.Error):
            return False
        if n <= 0 or i < 0 or i >= n:
            return False
        if seq in self.count and self.count[seq] != n:
            self.bad[seq] = "fragment count changed %d -> %d" % (self.count[seq], n)
            return False
        self.count[seq] = n
        self.parts.setdefault(seq, {})[i] = blob
        return True

    def raw(self, seq):
        """-> (record bytes, None) or (None, why not)."""
        n = self.count.get(seq)
        if not n:
            return None, "no fragment arrived"
        have = self.parts.get(seq, {})
        if len(have) < n:
            return None, "%d/%d fragments" % (len(have), n)
        raw = b"".join(have[i] for i in range(n))
        why = check_record(seq, raw)
        return (raw, None) if why is None else (None, why)



def check_record(seq, raw):
    """Judge one record by itself.  -> None if good, else why not."""
    recs, tail = M.parse_records(raw)
    if tail is not None:
        return "structure: %s" % tail["why"]
    if len(recs) != 1:
        return "%d records where one was asked for" % len(recs)
    r = recs[0]
    if r["seq"] != seq:
        return "seq %d arrived as %d" % (seq, r["seq"])
    if M.crc32(r["raw"][:M.O_CRC] + r["payload"]) != r["crc"]:
        return "crc32 mismatch"
    if hashlib.sha256(r["payload"]).digest() != r["sha"]:
        return "sha256(payload) mismatch"
    return None


def runs(seqs, cap):
    """[1,2,3,5,7,8] -> [(1,3),(5,5),(7,8)]; no run longer than cap.

    Consecutive holes are one request instead of one per record: the board
    re-reads from the first seq of the run, which is harmless (reading is
    idempotent) and keeps the 8 requests/s budget for the records that really
    are scattered.
    """
    out = []
    for s in sorted(seqs):
        if out and s == out[-1][1] + 1 and out[-1][1] - out[-1][0] + 1 < cap:
            out[-1] = (out[-1][0], s)
        else:
            out.append((s, s))
    return out


def _request(link, asm, frm, n, state, gap, timeout):
    wait = gap - (time.monotonic() - state["last"])
    if wait > 0:
        time.sleep(wait)
    state["last"] = time.monotonic()
    link.write(("BBQ|%d|%d\n" % (frm, n)).encode("ascii"))
    state["requests"] += 1
    limit = timeout if timeout is not None else 5.0 + 0.15 * n
    t_end = time.monotonic() + limit
    last = time.monotonic()
    while time.monotonic() < t_end:
        lines = link.read_lines()
        for line in lines:
            if line.startswith("BBD|"):
                if asm.feed(line):
                    state["lines"] += 1
                last = time.monotonic()
            elif line.startswith("BBX|"):
                return "done"
        # A lost BBX is normal; silence after the last fragment means the
        # request is over too.
        if time.monotonic() - last > IDLE_S:
            return "idle"
        time.sleep(0.02)
    return "timeout"


def fetch(link, frm, n, tries=MAX_TRIES, gap=REQ_GAP_S, timeout=None,
          quiet=False, log=print):
    """Fetch records [frm, frm+n).  -> dict(records, missing, reasons, stats).

    ``tries`` is the number of repair passes after the first read; 0 means
    "no repair, report what came", which is what the tests use to prove the
    repair is doing the work.
    """
    asm = Assembler()
    state = dict(requests=0, lines=0, last=0.0, recovered=0, first_pass_missing=0)
    attempts = {}

    def holes():
        return [s for s in range(frm, frm + n) if asm.raw(s)[0] is None]

    _request(link, asm, frm, n, state, gap, timeout)
    for s in range(frm, frm + n):
        attempts[s] = 1
    miss = holes()
    state["first_pass_missing"] = len(miss)
    while miss:
        again = [s for s in miss if attempts.get(s, 0) < max(0, tries)]
        if not again:
            break
        before = len(miss)
        for a, b in runs(again, BATCH):
            _request(link, asm, a, b - a + 1, state, gap, timeout)
            for s in range(a, b + 1):
                attempts[s] = attempts.get(s, 0) + 1
        miss = holes()
        state["recovered"] += before - len(miss)
        if not quiet:
            log("fetch: %d holes, %d repaired, %d left"
                % (before, before - len(miss), len(miss)))

    records, reasons = {}, {}
    for s in range(frm, frm + n):
        raw, why = asm.raw(s)
        if raw is None:
            reasons[s] = why
        else:
            records[s] = raw
    missing = sorted(reasons)
    return dict(records=records, missing=missing, reasons=reasons, stats=state)


def emit_dump(path, records):
    """Write records as the canonical BBD dump bb_verify.load_dump() reads.

    Sorted by seq with fragments in order, one record exactly once: the file
    is a container for the bytes, not a transcript of the radio.
    """
    with open(path, "w", encoding="ascii") as f:
        for seq in sorted(records):
            raw = records[seq]
            nfrag = (len(raw) + CHUNK - 1) // CHUNK
            for i in range(nfrag):
                blob = raw[i * CHUNK:(i + 1) * CHUNK]
                f.write("BBD|%d|%d|%d|%s\n"
                        % (seq, i, nfrag,
                           base64.b64encode(blob).decode("ascii")))


def report(res):
    """One honest line for the evidence file."""
    return ("records %d, missing %d, requests %d, fragments %d, "
            "first pass %d holes, repaired %d"
            % (len(res["records"]), len(res["missing"]),
               res["stats"]["requests"], res["stats"]["lines"],
               res["stats"]["first_pass_missing"], res["stats"]["recovered"]))
