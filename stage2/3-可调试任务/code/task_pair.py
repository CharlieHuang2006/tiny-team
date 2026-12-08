"""task_pair -- S2-10: the A/B double run, and the frame that proves it.

The coordinator pairs A's and B's MTR replies and emits one result; that
result is what goes to the Mac **and** to the card.  This module is the Mac
half of the format, and the reference the C implementation is tested against
(`mt_final.c`, replayed in `~/esp/mini-team/edge/bench/tools/test_mt_final.c`
with vectors frozen by `tools/gen_mt_final_vectors.py`).

    MTF|<task>|<case>|<final>|<va>|<vb>|<got_sha|->|<run>     coordinator -> B
    MTX|<task>|<case>|<final>|<va>|<vb>|<got_sha|->|<run>     coordinator -> Mac
    MTFR|<task>|<case>|<run>|<seq|->                         B -> coordinator -> Mac

`<run>` names one **dispatch** (S2-11 item 4): sha256(source)[:8] plus an 8-hex
nonce, 16 lowercase hex in total.  S2-10 used the source sha alone, i.e. the
identity of the solution, and that merged real events: three dispatches of the
same solution (A dropped each time) collapsed into one row.  The rule now is
"a resend of one dispatch is one row, a new dispatch is always a new row", and
the source sha prefix still says what ran.

Chain record (框架.md §6, S2-10 revision): source = 5, kind = 0, payload = the
MTF line without `MTF|` and without LF.

Nothing here touches a board; `live_client.py` is the part that does.
"""
import hashlib
import re
import time

import task_pack

VERDICTS = task_pack.VERDICTS            # PASS FAIL ERROR TIMEOUT MEMORY REJECTED
ABSENT = "-"
MISMATCH = "RUN_MISMATCH"
FINALS = VERDICTS + (MISMATCH,)

RUN_RE = re.compile(r"^[0-9a-f]{16}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
LINE_MAX = 240
DEDUP_SLOTS = 64


def run_id(src):
    """The identity of one *dispatch*: 16 hex.

    S2-10 used sha256(source)[:16], i.e. the identity of the solution.  The
    black box records events, so two dispatches of the same solution are two
    events and must not collapse into one row (S2-10 §10, cases 失败 27/28 of
    S2-11): the sha prefix still names *what* ran, an 8-hex nonce names *this*
    dispatch.  A resend of one dispatch reuses the returned id, so it stays one
    row; a new dispatch never reuses it.
    """
    return dispatch_id(src)


_DISPATCH = [0]


def dispatch_id(src, nonce=None):
    """16 lowercase hex: sha(source)[:8] + a per-dispatch 8-hex nonce."""
    head = hashlib.sha256(src.encode("utf-8")).hexdigest()[:8]
    if nonce is None:
        _DISPATCH[0] += 1
        nonce = "%d.%d" % (time.time_ns(), _DISPATCH[0])
    tail = hashlib.sha256(("%s|%s" % (src, nonce)).encode("utf-8")).hexdigest()[:8]
    return head + tail


def got_sha(got_repr):
    """sha256 of the bytes actually on the wire, or ABSENT if there were none."""
    if got_repr is None:
        return ABSENT
    return hashlib.sha256(got_repr.encode("utf-8")).hexdigest()


def pair(va, vb, ga, gb):
    """A/B rule.  Same function the dry-run uses, so the two cannot drift."""
    return task_pack.final_verdict(va, vb, ga, gb)


def check_final(va, vb, final):
    """-> [] if the triple can exist, else [reason].  Mirrors mt_check_final()."""
    why = []
    for name, v in (("va", va), ("vb", vb)):
        if v not in VERDICTS and v != ABSENT:
            why.append("%s=%r is not a verdict" % (name, v))
    if final not in FINALS:
        why.append("final=%r is not a verdict" % (final,))
    if why:
        return why
    absent = (va == ABSENT, vb == ABSENT)
    if absent == (True, True):
        why.append("both sides absent: nobody ran it")
    elif any(absent):
        if final != "ERROR":
            why.append("one side absent must be ERROR, not %s" % final)
    else:
        if final == "ERROR":
            # ERROR is a real verdict in this lane (an exception in the task),
            # so two ERRORs are ERROR.  It is only refused when it would hide
            # two *other* verdicts -- that is the judge lane's rule, and it was
            # copied here one step too literally: S2-10's first run dropped
            # every ERROR case at the coordinator ("pair dropped: no valid run
            # id"), which looked exactly like 26 silent cases.
            if not (va == vb == "ERROR"):
                why.append("both sides answered; ERROR would hide two verdicts")
        elif final != MISMATCH and not (va == vb == final):
            why.append("final %s contradicts %s/%s" % (final, va, vb))
    return why

def _line(tag, task_id, case_id, final, va, vb, sha, run):
    why = check_final(va, vb, final)
    if why:
        raise ValueError("; ".join(why))
    if sha != ABSENT and not HEX64.match(sha):
        raise ValueError("got_sha is neither 64 lowercase hex nor '-'")
    if not RUN_RE.match(run or ""):
        raise ValueError("run id must be 16 lowercase hex")
    line = "%s|%d|%d|%s|%s|%s|%s|%s" % (tag, task_id, case_id, final, va, vb,
                                        sha, run)
    if len(line) > LINE_MAX:
        raise ValueError("%d B over the %d B line limit" % (len(line), LINE_MAX))
    return line


def build_mtf(task_id, case_id, final, va, vb, sha, run):
    return _line("MTF", task_id, case_id, final, va, vb, sha, run)


def build_mtx(task_id, case_id, final, va, vb, sha, run):
    return _line("MTX", task_id, case_id, final, va, vb, sha, run)


def _parse_pair_line(line, tag):
    f = line.split("|")
    if len(f) != 8 or f[0] != tag:
        raise ValueError("not an %s line: %r" % (tag, line[:40]))
    task_id, case_id = int(f[1]), int(f[2])
    final, va, vb, sha, run = f[3], f[4], f[5], f[6], f[7]
    why = check_final(va, vb, final)
    if why:
        raise ValueError("; ".join(why))
    if sha != ABSENT and not HEX64.match(sha):
        raise ValueError("bad got_sha")
    if not RUN_RE.match(run):
        raise ValueError("bad run id")
    return dict(task_id=task_id, case_id=case_id, final=final, va=va, vb=vb,
                got_sha=sha, run=run)


def parse_mtx(line):
    """-> dict(task_id, case_id, final, va, vb, got_sha, run); ValueError else."""
    return _parse_pair_line(line, "MTX")


def parse_mtf(line):
    """Same fields as MTX; the tag differs so the two can never be confused."""
    return _parse_pair_line(line, "MTF")


def record_payload(line):
    """The card's payload for one MTF frame: minus tag, minus LF."""
    if not line.startswith("MTF|"):
        raise ValueError("not an MTF line")
    parse_mtf(line)          # refuse to hand out a payload nobody could parse
    return line[4:]


def build_receipt(task_id, case_id, run, seq):
    if not RUN_RE.match(run or ""):
        raise ValueError("run id must be 16 lowercase hex")
    t = ABSENT if seq is None or seq < 0 else str(int(seq))
    return "MTFR|%d|%d|%s|%s" % (task_id, case_id, run, t)


def parse_receipt(line):
    f = line.split("|")
    if len(f) != 5 or f[0] != "MTFR":
        raise ValueError("not an MTFR line: %r" % line[:40])
    task_id, case_id, run = int(f[1]), int(f[2]), f[3]
    if not RUN_RE.match(run):
        raise ValueError("bad run id")
    seq = None if f[4] == ABSENT else int(f[4])
    return dict(task_id=task_id, case_id=case_id, run=run, seq=seq)


def pay32(text):
    """FNV-1a of the record payload; mt_final.c's mt_pay32() is the same bytes."""
    h = 2166136261
    for b in text.encode("utf-8"):
        h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h


class Dedup(object):
    """B's 64-slot ring over (task, case, run, payload).

    The payload half was added in S2-10: the RUN_MISMATCH injection sends the
    same solution with a different final, and keying on the request alone kept
    the old verdict on the card (2 of 10 injections produced no record).
    """

    def __init__(self, slots=DEDUP_SLOTS):
        self.slots = slots
        self.seen = {}
        self.order = []

    def lookup(self, task_id, case_id, run, payload):
        return self.seen.get((task_id, case_id, run, pay32(payload)))

    def put(self, task_id, case_id, run, payload, seq):
        key = (task_id, case_id, run, pay32(payload))
        if key not in self.seen:
            self.order.append(key)
            if len(self.order) > self.slots:
                self.seen.pop(self.order.pop(0), None)
        self.seen[key] = seq

