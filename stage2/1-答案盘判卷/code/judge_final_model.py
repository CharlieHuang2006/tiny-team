"""judge_final_model -- the S2-07 final-judgement frame, platform-free.

S2-05 stopped at "the coordinator pairs the two ASR lines and prints one
answer".  That answer never reached the card, so a label on the Mac could not be
proved to correspond to a record.  S2-07 adds exactly that hop:

    coordinator --ASF--> B --(record + ASFR)--> coordinator --> Mac

This module is the Mac/Python twin of `edge/bench/main/judge_final.c`.  Both are
written from the same table (框架.md §10) and `tools/gen_judge_final_vectors.py`
freezes this module's output into `judge_final_vectors.h`, so a byte that
differs between the two shows up as a red host test, not as a label that
silently disagrees with the card.

Frames (ASCII, one line each, LF terminated on the wire):

    ASF|<req>|<task>|<case>|<va>|<vb>|<final>|<got_sha256 hex 64>
    ASFR|<req>|<seq>              B wrote a record at <seq>
    ASFR|<req>|<->                B did not write one (down, card error, ...)

`va` / `vb` are one judge's verdict or `-` when that judge did not answer.  A
missing judge is not a verdict and never becomes one: `final` is then ERROR.
`final` is JUDGE_MISMATCH only when both judges answered and disagreed.

The record payload is the frame without its tag and without the LF:

    <req>|<task>|<case>|<va>|<vb>|<final>|<got_sha256 hex 64>

so a card record and a Mac label compare field by field with no decoder, and
the record's `src` byte (JUDGEFINAL = 4) says what it is.
"""
import re

LINE_MAX = 240
VERDICTS = ("PASS", "FAIL", "UNKNOWN", "ERROR")
FINALS = VERDICTS + ("JUDGE_MISMATCH",)
ABSENT = "-"

_U32 = re.compile(r"^(0|[1-9][0-9]{0,9})$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class FrameError(ValueError):
    """Anything the frame may not say.  The board never guesses."""


def _u32(text):
    if not isinstance(text, str) or not _U32.match(text):
        raise FrameError("bad u32 %r" % (text,))
    v = int(text)
    if v > 0xFFFFFFFF:
        raise FrameError("u32 out of range %r" % (text,))
    return v


def _verdict_or_absent(text, which):
    if text == ABSENT:
        return ABSENT
    if text not in VERDICTS:
        raise FrameError("%s is not a verdict: %r" % (which, text))
    return text


def check_final(va, vb, final):
    """The rule, in one place: what `final` is allowed to be, given va/vb.

    * both absent -> refused (a judgement nobody made is not a judgement)
    * one absent  -> ERROR (S2-05: the missing judge is an error, never a
                     reason to trust the one that answered)
    * both present -> a real verdict, or JUDGE_MISMATCH
    """
    if va == ABSENT and vb == ABSENT:
        raise FrameError("both judges absent")
    if final not in FINALS:
        raise FrameError("not a final verdict: %r" % (final,))
    absent = (va == ABSENT) or (vb == ABSENT)
    if absent:
        if final != "ERROR":
            raise FrameError("one judge absent but final is %r" % (final,))
        return final
    if final == "ERROR":
        raise FrameError("both judges answered but final is ERROR")
    return final


def build_final(req, task, case, va, vb, final, got_sha):
    """One ASF frame as bytes, LF included.  Raises FrameError, never guesses."""
    va = _verdict_or_absent(va, "va")
    vb = _verdict_or_absent(vb, "vb")
    check_final(va, vb, final)
    got = got_sha.hex() if isinstance(got_sha, (bytes, bytearray)) else str(got_sha)
    if not _HEX64.match(got):
        raise FrameError("got_sha must be 64 lowercase hex chars")
    line = "ASF|%d|%d|%d|%s|%s|%s|%s\n" % (int(req), int(task), int(case),
                                           va, vb, final, got)
    if len(line) > LINE_MAX:
        raise FrameError("line is %d B, limit %d" % (len(line), LINE_MAX))
    return line.encode("ascii")


def parse_final(line):
    """Strict parse of one ASF frame -> dict.  FrameError on any deviation."""
    if isinstance(line, bytes):
        line = line.decode("ascii", "strict")
    if not line.endswith("\n"):
        raise FrameError("line must end with LF")
    if len(line) > LINE_MAX:
        raise FrameError("line is %d B, limit %d" % (len(line), LINE_MAX))
    parts = line[:-1].split("|")
    if len(parts) != 8 or parts[0] != "ASF":
        raise FrameError("ASF needs 8 fields")
    return _record(parts[1:])


def _record(fields):
    """fields = [req, task, case, va, vb, final, hex] -> dict, strict."""
    if len(fields) != 7:
        raise FrameError("record needs 7 fields")
    va = _verdict_or_absent(fields[3], "va")
    vb = _verdict_or_absent(fields[4], "vb")
    final = fields[5]
    if not _HEX64.match(fields[6]):
        raise FrameError("got_sha must be 64 lowercase hex chars")
    check_final(va, vb, final)
    return dict(req=_u32(fields[0]), task=_u32(fields[1]),
                case=_u32(fields[2]), va=va, vb=vb, final=final,
                got_sha=bytes.fromhex(fields[6]))


def final_payload(rec):
    """The record payload for one parsed ASF frame: the frame, tag removed."""
    return ("%d|%d|%d|%s|%s|%s|%s" % (rec["req"], rec["task"], rec["case"],
                                      rec["va"], rec["vb"], rec["final"],
                                      rec["got_sha"].hex())).encode("ascii")


def parse_payload(payload):
    """The inverse of final_payload(), for the chain-vs-jsonl crosscheck."""
    if isinstance(payload, bytes):
        payload = payload.decode("ascii", "strict")
    return _record(payload.split("|"))


def receipt_frame(req, seq):
    """B -> coordinator.  seq None means "no record", which the Mac must keep
    as bb_seq=null + unlogged; it may never be filled in by assumption."""
    body = ABSENT if seq is None else str(int(seq))
    line = "ASFR|%d|%s\n" % (int(req), body)
    if len(line) > LINE_MAX:
        raise FrameError("receipt too long")
    return line.encode("ascii")


def parse_receipt(line):
    """-> dict(req=int, seq=int|None).  FrameError on anything else."""
    if isinstance(line, bytes):
        line = line.decode("ascii", "strict")
    if not line.endswith("\n"):
        raise FrameError("line must end with LF")
    parts = line[:-1].split("|")
    if len(parts) != 3 or parts[0] != "ASFR":
        raise FrameError("ASFR needs 3 fields")
    req = _u32(parts[1])
    if parts[2] == ABSENT:
        return dict(req=req, seq=None)
    if not _U32.match(parts[2]):
        raise FrameError("bad seq %r" % (parts[2],))
    return dict(req=req, seq=int(parts[2]))


def is_console_spoof(line):
    """The coordinator's console is the Mac's serial port.  A final-judgement
    frame may only be produced by the coordinator's own pairing logic, so a
    console line that claims to be one is a spoof and is dropped (E_SPOOF).

    Same predicate as jf_console_spoof() in judge_final.c: one implementation,
    two readers."""
    if isinstance(line, bytes):
        line = line.decode("ascii", "replace")
    return line.startswith("ASF|") or line.startswith("ASFR|")


DEDUP_SLOTS = 64


class Dedup:
    """B's "one record per req" table.

    A resent ASF must not write a second record: the Mac retries a lost reply
    with the same req (judge_serial.judge_once), so duplicates are normal, and
    "two records for one judgement" would make the chain count lie.  The table
    keeps the last DEDUP_SLOTS reqs; an evicted req may be written again, which
    is why the Mac's retry window (a few seconds) is far inside a 64-slot
    history at the measured 4-5 judgements a second.
    """

    def __init__(self, slots=DEDUP_SLOTS):
        self.slots = slots
        self.req = [None] * slots
        self.seq = [None] * slots
        self.tick = 0

    def lookup(self, req):
        for i in range(self.slots):
            if self.req[i] == req:
                return self.seq[i]
        return None

    def put(self, req, seq):
        i = self.tick % self.slots
        self.tick += 1
        self.req[i] = req
        self.seq[i] = seq
        return seq
