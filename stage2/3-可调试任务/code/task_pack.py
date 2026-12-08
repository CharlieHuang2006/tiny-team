"""task_pack -- task dict -> shard frames, and verdict rows -> reply frames.

Same framing mechanics as S2-02r (ASU/AS2), new prefixes so the two lanes can
never be confused on one wire:

    MTU|<task>|<len>|<sha256 hex>                source header
    MTS|<task>|<i>|<n>|<b64, <=128 B raw>        source shards
    MTC|<task>|<case>|<len>|<sha256 hex>         case header (payload below)
    MCS|<task>|<case>|<i>|<n>|<b64>              case shards

    MTR|<task>|<case>|<verdict>|<exc|->|<line|->|<ms>|<got_len>|<trunc>|<sha256|->
    MTB|<task>|<case>|<i>|<n>|<b64>              got_repr content shards

    MTF|<task>|<case>|<final>|<va>|<vb>|<got_sha256>   middleman -> B (chain)

Every frame is one ASCII line <= 240 B, LF terminated on the wire (S2-05 bug 2:
the console dropped LF and every AS-frame was rejected; the same rule applies
here).  The case payload is `repr((args, expect))`, a Python literal: both the
board parser and the Mac model can compile it without json/io, which are on
the sandbox ban list.
"""
import base64
import hashlib
import re

MAX_LINE = 240
# S2-11: the dispatch id MTU may carry; same 16-lowercase-hex rule as task_pair.
_RUN_RE = re.compile(r"^[0-9a-f]{16}$")
SHARD = 128
HEX64 = re.compile(r"^[0-9a-f]{64}$")

VERDICTS = ("PASS", "FAIL", "ERROR", "TIMEOUT", "MEMORY", "REJECTED")


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _b64(b):
    return base64.b64encode(b).decode("ascii")


def _unb64(s):
    return base64.b64decode(s.encode("ascii"), validate=True)


def _shards(prefix, data):
    raw = [data[i:i + SHARD] for i in range(0, len(data), SHARD)]
    if not raw:
        raw = [b""]
    n = len(raw)
    return ["%s|%d|%d|%s" % (prefix, i, n, _b64(chunk))
            for i, chunk in enumerate(raw)]


def case_payload(case):
    data = repr((tuple(case["args"]), case["expect"]))
    return data.encode("utf-8")


class _Parts(object):
    def __init__(self):
        self.want = {}
        self.meta = {}

    def add(self, slot, i, n, chunk):
        self.want[slot] = n
        self.meta.setdefault(slot, {})[i] = chunk

    def get(self, slot):
        n = self.want.get(slot)
        if n is None:
            raise ValueError("no shards for %r" % (slot,))
        parts = self.meta[slot]
        if sorted(parts) != list(range(n)):
            raise ValueError("slot %r: have %d of %d shards"
                             % (slot, len(parts), n))
        return b"".join(parts[i] for i in range(n))


def pack_task(task):
    """-> list of frame lines (no LF); raises ValueError on oversize.

    MTU's optional fifth field is the dispatch id (S2-11 item 4).  When the
    caller does not name one, the coordinator falls back to sha[:16] -- the
    S2-09/S2-10 reading of the field -- so an old pack on the wire still means
    what it meant.
    """
    src = task["src"].encode("utf-8")
    tid = task["task_id"]
    head = "MTU|%d|%d|%s" % (tid, len(src), _sha(src))
    run = task.get("run")
    if run is not None:
        if not _RUN_RE.match(run):
            raise ValueError("run id must be 16 lowercase hex: %r" % (run,))
        head += "|" + run
    out = [head]
    out += _shards("MTS|%d" % tid, src)
    for case in task["cases"]:
        data = case_payload(case)
        out.append("MTC|%d|%d|%d|%s" % (tid, case["case_id"], len(data),
                                        _sha(data)))
        out += _shards("MCS|%d|%d" % (tid, case["case_id"]), data)
    for line in out:
        if len(line) > MAX_LINE:
            raise ValueError("frame over %d B: %d" % (MAX_LINE, len(line)))
    return out


def wire(lines):
    """Frames as they go on the wire: LF terminated, every line."""
    return "".join(line + "\n" for line in lines)


def _entry_of(src):
    m = re.search(r"(?m)^[ \t]*def[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*\(", src)
    if not m:
        raise ValueError("no def in source")
    return m.group(1)


def unpack_task(lines):
    """-> task dict; verifies length + sha256 of source and every case."""
    if not lines:
        raise ValueError("empty frame list")
    head = lines[0].split("|")
    if len(head) not in (4, 5) or head[0] != "MTU":
        raise ValueError("first frame must be MTU")
    tid, slen, ssha = int(head[1]), int(head[2]), head[3]
    if not HEX64.match(ssha):
        raise ValueError("MTU sha is not 64 lowercase hex")
    run = None
    if len(head) == 5:
        if not _RUN_RE.match(head[4]):
            raise ValueError("MTU run is not 16 lowercase hex")
        run = head[4]
    src_parts = _Parts()
    case_meta = {}
    case_parts = {}
    for line in lines[1:]:
        f = line.split("|")
        if f[0] == "MTU":
            raise ValueError("second MTU in one task")
        elif f[0] == "MTS":
            if int(f[1]) != tid:
                raise ValueError("MTS for another task")
            src_parts.add("src", int(f[2]), int(f[3]), _unb64(f[4]))
        elif f[0] == "MTC":
            if int(f[1]) != tid:
                raise ValueError("MTC for another task")
            cid, clen, csha = int(f[2]), int(f[3]), f[4]
            if not HEX64.match(csha):
                raise ValueError("MTC sha is not 64 lowercase hex")
            case_meta[cid] = (clen, csha)
            case_parts[cid] = _Parts()
        elif f[0] == "MCS":
            cid = int(f[2])
            if cid not in case_parts:
                raise ValueError("MCS before its MTC")
            case_parts[cid].add("c", int(f[3]), int(f[4]), _unb64(f[5]))
        else:
            raise ValueError("unexpected frame %r" % f[0])

    src = src_parts.get("src")
    if len(src) != slen or _sha(src) != ssha:
        raise ValueError("source length/sha mismatch")
    text = src.decode("utf-8")
    cases = []
    for cid in sorted(case_meta):
        data = case_parts[cid].get("c")
        clen, csha = case_meta[cid]
        if len(data) != clen or _sha(data) != csha:
            raise ValueError("case %d length/sha mismatch" % cid)
        args, expect = eval(data.decode("utf-8"), {"__builtins__": {}}, {})
        cases.append({"case_id": cid, "args": list(args), "expect": expect})
    task = {"task_id": tid, "entry": _entry_of(text), "src": text,
            "cases": cases}
    if run is not None:
        task["run"] = run
    return task


def pack_reply(task_id, case_id, row):
    """-> list of reply frames for one case result."""
    got = row.get("got_repr")
    ms = row.get("ms")
    if ms is None:
        ms = -1
    if got is None:
        data = b""
        gsha = "-"
        glen = 0
    else:
        data = got.encode("utf-8")
        gsha = _sha(data)
        glen = len(data)
    exc = row.get("exc_type") or "-"
    line = row.get("exc_line")
    line_s = "-" if line is None else str(int(line))
    out = ["MTR|%d|%d|%s|%s|%s|%d|%d|%d|%s"
           % (task_id, case_id, row["verdict"], exc, line_s, ms, glen,
              1 if row.get("trunc") else 0, gsha)]
    out += _shards("MTB|%d|%d" % (task_id, case_id), data)
    for line_ in out:
        if len(line_) > MAX_LINE:
            raise ValueError("reply frame over %d B" % MAX_LINE)
    return out


def parse_reply(lines):
    """-> row dict (verdict/got_repr/exc_type/exc_line/ms/trunc)."""
    head = None
    parts = _Parts()
    for line in lines:
        f = line.split("|")
        if f[0] == "MTR":
            if head is not None:
                raise ValueError("two MTR frames")
            if len(f) != 10:
                raise ValueError("MTR needs 10 fields")
            head = f
        elif f[0] == "MTB":
            parts.add("g", int(f[3]), int(f[4]), _unb64(f[5]))
        else:
            raise ValueError("unexpected reply frame %r" % f[0])
    if head is None:
        raise ValueError("no MTR")
    _, tid, cid, verdict, exc, line_s, ms, glen, trunc, gsha = head
    if verdict not in VERDICTS:
        raise ValueError("unknown verdict %r" % verdict)
    data = parts.get("g") if "g" in parts.want else b""
    if len(data) != int(glen):
        raise ValueError("got_repr length mismatch")
    if gsha != "-" and _sha(data) != gsha:
        raise ValueError("got_repr sha mismatch")
    return {
        "task_id": int(tid),
        "case_id": int(cid),
        "verdict": verdict,
        "got_repr": data.decode("utf-8") if data else None,
        "exc_type": None if exc == "-" else exc,
        "exc_line": None if line_s == "-" else int(line_s),
        "ms": int(ms) if int(ms) >= 0 else None,
        "trunc": bool(int(trunc)),
    }


def final_verdict(va, vb, ga, gb):
    """A/B rule: a missing judge or any difference is never PASS."""
    if va is None or vb is None:
        return "ERROR"
    if va != vb or ga != gb:
        return "RUN_MISMATCH"
    return va


def pack_final(task_id, case_id, va, vb, got_a, got_b):
    final = final_verdict(va, vb, got_a, got_b)
    sha = "-" if got_a is None or got_a != got_b else _sha(got_a.encode())
    return "MTF|%d|%d|%s|%s|%s|%s" % (task_id, case_id, final, va or "-",
                                      vb or "-", sha)


