"""judge_model -- the answer-card judge, as a board-side reference model.

The board judges *results*, not code: the SLM's program runs on the Mac, its
output goes over the link, and the board compares a hash of the normalised
output with a hash stored on the card.  That is the whole design, and it has
one consequence worth stating loudly: **the expected answer never has to be on
the wire, and never is**.  A short answer like ``42`` has a SHA-256 anyone can
reverse with a dictionary, so a reply that carried either the expected hash or
the expected output would leak the answer.  Replies carry only what was
computed from the submission.

Card files (little-endian, fixed width, so a lookup is a binary search and the
library is never read whole):

    ans.bin   header 32 B + N entries of 48 B, sorted by (task_id, case_id)
      header: 'ANS1' u32 | ver u8 | pad3 | count u32 | pad16
      entry : task u32 | case u32 | norm u8 | pad3 | out_sha[32] | reserved[4]
    ans.man   64 B: 'ANM1' u32 | ver u8 | pad3 | count u32 | bank_sha256[32] |
              crc32 u32 | pad16

``ans.man.bank_sha256`` is the digest of the whole ``ans.bin``; A verifies it
before it trusts its own copy of the index, and the Mac compares the same value
after an upload.

Wire (see 框架.md for the byte table):

    ASQ|<req>|<task>|<case>|<len>|<sha256(submission)>\n     request header
    AS1|<req>|<i>|<n>|<b64>\n                               submission fragment
    ASR|<req>|<task>|<case>|<verdict>|<got_sha>|<judge>\n    one judge's answer
    ASM|<req>|<task>|<case>|<verdict_a>|<verdict_b>|<got_sha>\n  disagreement

``verdict`` is PASS / FAIL / UNKNOWN / ERROR.  ``judge`` is A or B.
"""
import base64
import hashlib
import re
import struct
import zlib

LIB_MAGIC = 0x31534E41          # 'ANS1'
MAN_MAGIC = 0x314D4E41          # 'ANM1'
LIB_VER = 1
LIB_HEADER = 32
ENTRY_LEN = 48
MAN_LEN = 64

NORM_EXACT = 0
NORM_RSTRIP = 1
NORM_NAMES = {0: "exact", 1: "rstrip_lines"}

VERDICT_PASS = "PASS"
VERDICT_FAIL = "FAIL"
VERDICT_UNKNOWN = "UNKNOWN"
VERDICT_ERROR = "ERROR"
VERDICT_MISMATCH = "JUDGE_MISMATCH"

MAX_LINE = 240
CHUNK = 128


def crc32(body: bytes) -> int:
    return zlib.crc32(body) & 0xFFFFFFFF


def normalize(kind: int, data: bytes) -> bytes:
    """The only two normalisations the first version allows.

    exact          -- byte for byte.
    rstrip_lines   -- strip trailing spaces/tabs/CR from every line, then drop
                      trailing empty lines.  It forgives a stray space at the
                      end of a line and a missing final newline; it does not
                      forgive a changed character, which is exactly the line
                      the bank's wrong solutions are built to stand on.
    """
    if kind == NORM_EXACT:
        return data
    if kind != NORM_RSTRIP:
        raise ValueError("unknown normalisation %r" % (kind,))
    lines = [ln.rstrip(b" \t\r") for ln in data.split(b"\n")]
    while lines and lines[-1] == b"":
        lines.pop()
    return b"\n".join(lines)


def out_hash(kind: int, data: bytes) -> bytes:
    return hashlib.sha256(normalize(kind, data)).digest()


def entry_bytes(task: int, case: int, kind: int, sha: bytes) -> bytes:
    if len(sha) != 32:
        raise ValueError("sha must be 32 bytes")
    return struct.pack("<IIB3x", task, case, kind) + sha + b"\0" * 4


def pack_library(entries) -> bytes:
    """entries: iterable of (task, case, norm, sha32).  Sorted, deduped."""
    seen = {}
    for task, case, kind, sha in entries:
        key = (int(task), int(case))
        if key in seen:
            raise ValueError("duplicate case %r in the library" % (key,))
        seen[key] = (int(kind), sha)

    body = bytearray()
    for (task, case) in sorted(seen):
        kind, sha = seen[(task, case)]
        body += entry_bytes(task, case, kind, sha)

    head = struct.pack("<IB3xI", LIB_MAGIC, LIB_VER, len(seen)) + b"\0" * 20
    if len(head) != LIB_HEADER:
        raise AssertionError("header must be %d bytes" % LIB_HEADER)
    return head + bytes(body)


def manifest_bytes(lib: bytes) -> bytes:
    count = (len(lib) - LIB_HEADER) // ENTRY_LEN
    body = struct.pack("<IB3xI", MAN_MAGIC, LIB_VER, count)
    body += hashlib.sha256(lib).digest() + struct.pack("<I", 0) + b"\0" * 16
    body = bytearray(body)
    struct.pack_into("<I", body, 44, crc32(bytes(body[:44])))
    return bytes(body)


# ---------------------------------------------------------------------------
# reading the card library (the board seeks; the model slices)
# ---------------------------------------------------------------------------
def lib_count(lib: bytes) -> int:
    if len(lib) < LIB_HEADER:
        raise ValueError("library shorter than its header")
    magic, ver, count = struct.unpack_from("<IB3xI", lib, 0)
    if magic != LIB_MAGIC or ver != LIB_VER:
        raise ValueError("not an ans.bin (magic %08x ver %d)" % (magic, ver))
    if len(lib) != LIB_HEADER + count * ENTRY_LEN:
        raise ValueError("library length does not match its count")
    return count


def bank_sha(lib: bytes) -> bytes:
    return hashlib.sha256(lib).digest()


def entry_at(lib: bytes, i: int):
    off = LIB_HEADER + i * ENTRY_LEN
    task, case, kind = struct.unpack_from("<IIB", lib, off)
    return dict(index=i, task=task, case=case, norm=kind,
                sha=lib[off + 12:off + 44])


def _key(entry):
    return (entry["task"], entry["case"])


def lookup(lib: bytes, task: int, case: int):
    """Binary search by (task, case): the index is sorted, so the board never
    reads the whole library -- it seeks to the middle entry, compares, and
    halves.  A 30 GB library and a 30 KB one cost the same number of reads."""
    lo, hi = 0, lib_count(lib) - 1
    want = (task, case)
    while lo <= hi:
        mid = (lo + hi) // 2
        e = entry_at(lib, mid)
        if _key(e) < want:
            lo = mid + 1
        elif _key(e) > want:
            hi = mid - 1
        else:
            return e
    return None


def judge(lib: bytes, task: int, case: int, submission: bytes, judge_id="B"):
    """One judge's answer.  UNKNOWN is a distinct verdict, not a FAIL: a case
    the library does not have tells us nothing about the submission."""
    e = lookup(lib, task, case)
    if e is None:
        return dict(verdict=VERDICT_UNKNOWN, got_sha=hashlib.sha256(submission).digest(),
                    judge=judge_id, norm=None)
    got = out_hash(e["norm"], submission)
    verdict = VERDICT_PASS if got == e["sha"] else VERDICT_FAIL
    return dict(verdict=verdict, got_sha=got, judge=judge_id, norm=e["norm"])


def pair_verdict(a: dict, b: dict) -> str:
    """Coordinator rule.  A missing judge is ERROR; two judges that disagree are
    JUDGE_MISMATCH, which is never a PASS even when one of them said PASS."""
    if a is None or b is None:
        return VERDICT_ERROR
    if a["verdict"] == b["verdict"] and a["got_sha"] == b["got_sha"]:
        return a["verdict"]
    return VERDICT_MISMATCH


# ---------------------------------------------------------------------------
# wire
# ---------------------------------------------------------------------------
class FrameError(ValueError):
    pass


def _line(fields) -> bytes:
    line = ("|".join(str(f) for f in fields) + "\n").encode("ascii")
    if len(line) > MAX_LINE:
        raise FrameError("line is %d bytes, limit %d" % (len(line), MAX_LINE))
    return line


def request_frame(req: int, task: int, case: int, data: bytes) -> bytes:
    """The header that says what the fragments mean.  It carries the SHA-256 of
    what the *Mac* believes it sent; the board compares that with what it
    reassembled, and a mismatch is an ERROR rather than a guess."""
    return _line(["ASQ", req, task, case, len(data),
                  hashlib.sha256(data).hexdigest()])


def submission_frames(req: int, data: bytes):
    chunks = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [b""]
    return [_line(["AS1", req, i, len(chunks),
                   base64.b64encode(c).decode("ascii")])
            for i, c in enumerate(chunks)]


def frames_for_submission(req: int, task: int, case: int, data: bytes):
    # An empty answer is complete at the header: sending an empty AS1 as well
    # would be a fragment for a request the board has already answered.
    out = [request_frame(req, task, case, data)]
    if data:
        out += submission_frames(req, data)
    return out


def reply_frame(req: int, task: int, case: int, verdict: str, got_sha: bytes,
                judge_id: str) -> bytes:
    return _line(["ASR", req, task, case, verdict, got_sha.hex(), judge_id])


def mismatch_frame(req: int, task: int, case: int, va: str, vb: str,
                   got_sha: bytes) -> bytes:
    return _line(["ASM", req, task, case, va, vb, got_sha.hex()])


def parse(line: bytes) -> dict:
    """Parse any AS* line strictly.  Unknown or malformed -> FrameError."""
    if isinstance(line, str):
        line = line.encode("ascii")
    if not line.endswith(b"\n"):
        raise FrameError("line must end with LF")
    if len(line) > MAX_LINE:
        raise FrameError("line is %d bytes, limit %d" % (len(line), MAX_LINE))
    parts = line[:-1].decode("ascii").split("|")
    kind = parts[0]

    def num(x):
        return int(x)

    try:
        if kind == "ASQ":
            if len(parts) != 6:
                raise FrameError("ASQ needs 6 fields")
            return dict(t="ASQ", req=num(parts[1]), task=num(parts[2]),
                        case=num(parts[3]), length=num(parts[4]),
                        sha=parts[5])
        if kind == "AS1":
            if len(parts) != 5:
                raise FrameError("AS1 needs 5 fields")
            chunk = base64.b64decode(parts[4], validate=True)
            if len(chunk) > CHUNK:
                raise FrameError("chunk over %d bytes" % CHUNK)
            return dict(t="AS1", req=num(parts[1]), i=num(parts[2]),
                        n=num(parts[3]), chunk=chunk)
        if kind == "ASR":
            if len(parts) != 7:
                raise FrameError("ASR needs 7 fields")
            if parts[4] not in (VERDICT_PASS, VERDICT_FAIL, VERDICT_UNKNOWN,
                                VERDICT_ERROR):
                raise FrameError("bad verdict %r" % parts[4])
            sha = bytes.fromhex(parts[5])
            if len(sha) != 32:
                raise FrameError("got_sha must be 32 bytes")
            if parts[6] not in ("A", "B"):
                raise FrameError("bad judge %r" % parts[6])
            return dict(t="ASR", req=num(parts[1]), task=num(parts[2]),
                        case=num(parts[3]), verdict=parts[4], got_sha=sha,
                        judge=parts[6])
        if kind == "ASM":
            if len(parts) != 7:
                raise FrameError("ASM needs 7 fields")
            sha = bytes.fromhex(parts[6])
            if len(sha) != 32:
                raise FrameError("got_sha must be 32 bytes")
            return dict(t="ASM", req=num(parts[1]), task=num(parts[2]),
                        case=num(parts[3]), a=parts[4], b=parts[5], got_sha=sha)
    except (ValueError, IndexError) as e:
        if isinstance(e, FrameError):
            raise
        raise FrameError("bad field: %s" % e)
    raise FrameError("unknown frame %r" % kind)


def assemble_reply(req: int, task: int, case: int, a: dict, b: dict) -> bytes:
    """What the coordinator sends back: one line, no expected hash, no answer.

    ASM when the two judges disagree; ASR when they agree (with the judge that
    answered, so a single-judge answer is visible as such).
    """
    final = pair_verdict(a, b)
    got = (a or b)["got_sha"]
    if final == VERDICT_MISMATCH:
        return mismatch_frame(req, task, case, a["verdict"], b["verdict"], got)
    judge_id = a["judge"] if a else b["judge"]
    return reply_frame(req, task, case, final, got, judge_id)


# ---------------------------------------------------------------------------
# a judge session: request header + fragments -> one reply
# ---------------------------------------------------------------------------
class Session:
    """One judge receiving one request.  Strict on purpose.

    The header states the length and the digest of the submission.  If what the
    fragments reassemble to disagrees with either, the answer is ERROR -- never
    a verdict on the part that did arrive, because "judge half the output" is
    how a truncated program turns into a PASS.
    """

    def __init__(self, lib: bytes, judge_id="B"):
        self.lib = lib
        self.judge_id = judge_id
        self.req = None
        self.task = None
        self.case = None
        self.length = None
        self.sha = None
        self.n = None
        self.parts = {}

    def _error(self, got_sha=None):
        return reply_frame(self.req, self.task if self.task is not None else 0,
                           self.case if self.case is not None else 0,
                           VERDICT_ERROR,
                           got_sha or bytes(32), self.judge_id)

    def feed(self, line: bytes):
        """-> reply bytes when the request is finished, else None.

        Raises FrameError for a line that is not a valid frame; the board would
        log it and drop it, and the Mac never gets a verdict -- which is the
        correct outcome for a broken request.
        """
        f = parse(line)
        if f["t"] == "ASQ":
            stale = None
            if self.req is not None:
                # A new request replaces an unfinished one.  The *old* one gets
                # ERROR: half a submission must never be graded, and it must
                # not vanish without an answer either.
                stale = reply_frame(self.req, self.task or 0, self.case or 0,
                                    VERDICT_ERROR, bytes(32), self.judge_id)
            self.req, self.task, self.case = f["req"], f["task"], f["case"]
            self.length, self.sha = f["length"], f["sha"]
            self.n, self.parts = None, {}
            if stale is not None:
                return stale
            if f["length"] == 0:
                return self._finish()
            return None

        if f["t"] != "AS1":
            raise FrameError("expected ASQ/AS1, got %s" % f["t"])
        if self.req is None or f["req"] != self.req:
            raise FrameError("fragment for an unknown request")
        if self.n is None:
            self.n = f["n"]
        elif self.n != f["n"]:
            raise FrameError("fragment count changed")
        self.parts[f["i"]] = f["chunk"]
        if len(self.parts) == self.n:
            return self._finish()
        return None

    def _finish(self):
        data = b"".join(self.parts[i] for i in sorted(self.parts))
        req, task, case = self.req, self.task, self.case
        self.req = None
        if len(data) != self.length or hashlib.sha256(data).hexdigest() != self.sha:
            return reply_frame(req, task, case, VERDICT_ERROR,
                               hashlib.sha256(data).digest(), self.judge_id)
        v = judge(self.lib, task, case, data, self.judge_id)
        return reply_frame(req, task, case, v["verdict"], v["got_sha"],
                           self.judge_id)



