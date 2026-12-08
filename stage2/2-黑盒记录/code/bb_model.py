"""bb_model -- the board-side reference model for the black-box log (子项目 2).

Given the exact bytes the Mac sends, produce the exact bytes that end up on the
card.  The firmware implements the same rules; this file is what it is compared
against, byte for byte.

Reused from the bench's existing memory lane (ledger.h / mem_dump.py):
  * CRC32 convention -- ``zlib.crc32(body)``, i.e. what
    ``esp_rom_crc32_le(0, ...)`` produces;
  * the shape of the chain step -- ``SHA256(prev || le64(seq) || <content>)``;
  * the rule that the chain head is derived data and stays outside the CRC.

Changed from ledger on purpose (S2-02 defect, Gary's repro): ledger chains the
CRC32 itself.  CRC32 is linear over GF(2), so an edit plus 32 bits of freedom
elsewhere in the record restores it exactly, and the chain never notices.  Here
the third input is SHA-256 over everything the CRC covers (header[0..104) and
the payload), and the CRC is kept only as the cheap "was this record cut short"
test.

Not reused: the 128-byte fixed slot.  A black-box log must keep the whole
payload (that is the point -- an independent copy), and a line can be hundreds
of bytes.  The record here is a 140-byte header followed by the payload.

Card layout (little-endian, byte-exact):

    off  size field
      0     4 magic       0x31524242 ('BBR1')
      4     1 ver         1
      5     1 flags       0 (reserved)
      6     1 source      0 heartbeat, 1 minitask, 2 minireply, 3 sys
      7     1 kind        0 line, 1 frag_lost, 2 boot
      8     8 seq         first record on a card is 0, then +1
     16     8 t_board_ms  board monotonic clock at the write, ms
     24     4 boot_count  the board's boot counter
     28     8 t_host_ms   Mac's UTC ms (0 when the Mac did not say)
     36     4 payload_len bytes of payload after the header
     40    32 sha256(payload)
     72    32 prev_hash   rec_hash of the previous record (zeros for seq 0)
    104     4 crc         CRC32 over bytes [0,104) *and* the payload
    108    32 rec_hash    SHA256(prev_hash || le64(seq) || sha256(hdr[0..104)||payload))
    140   ... payload

Wire format (Mac -> coordinator -> unit B), one ASCII line per fragment:

    BB1|<msg_id>|<t_host_ms>|<src>|<kind>|<frag_i>|<frag_n>|<base64 payload>\\n

Every field is decimal except the last: standard base64 with padding.  The
whole line, newline included, must be <= 240 bytes -- the line limit project T
measured.  With 128-byte chunks the longest line is 213 bytes.

The board never parses a payload: it is bytes on their way to the card, and the
only thing the board does with it is hash it.
"""
import base64
import binascii
import hashlib
import json
import struct
import zlib

MAGIC = 0x31524242          # 'BBR1' little-endian on the card
VER = 1
HEADER_LEN = 140

O_MAGIC, O_VER, O_FLAGS, O_SRC, O_KIND = 0, 4, 5, 6, 7
O_SEQ, O_TBOARD, O_BOOT, O_THOST, O_PLEN = 8, 16, 24, 28, 36
O_SHA, O_PREV, O_CRC, O_HASH = 40, 72, 104, 108
O_PAYLOAD = HEADER_LEN

SRC_HEARTBEAT, SRC_MINITASK, SRC_MINIREPLY, SRC_SYS = 0, 1, 2, 3
# S2-07: the final (paired) judgement, written by unit B.  The payload is
# "<req>|<task>|<case>|<va>|<vb>|<final>|<got_sha hex>", the ASF frame without
# its tag and LF (framework §10 of subproject 1).
SRC_JUDGEFINAL = 4
# S2-10: one record per paired A/B run, written by unit B from the coordinator's
# MTF frame.  Payload is the MTF line minus its tag and LF; <run> (the source
# sha prefix) is what keeps 282 rows from collapsing into 60.
SRC_TASK = 5
SRC_NAMES = {0: "heartbeat", 1: "minitask", 2: "minireply", 3: "sys",
             4: "judgefinal", 5: "task"}

KIND_LINE, KIND_FRAG_LOST, KIND_BOOT = 0, 1, 2
KIND_NAMES = {0: "line", 1: "frag_lost", 2: "boot"}

MAX_LINE = 240              # transport limit, newline included
CHUNK = 128                 # payload bytes per frame (worst-case line: 213 B)
FRAG_TIMEOUT_MS = 2000      # documented board-side timeout (see 框架.md)

CARD_DIR = "/usb/s2/bb"
SEGMENT_BYTES = 8 * 1024 * 1024
SEGMENT_NAMES = ("bb.bin", "bb.001", "bb.002")


class FrameError(ValueError):
    """A wire line that does not conform.  The board must not guess."""


def crc32(body: bytes) -> int:
    """The firmware's CRC32: esp_rom_crc32_le(0, buf, n) == zlib.crc32(buf)."""
    return zlib.crc32(body) & 0xFFFFFFFF


def chain_step(prev: bytes, seq: int, body_digest: bytes) -> bytes:
    """rec_hash_k = SHA256(rec_hash_{k-1} || le64(seq_k) || body_digest_k).

    ``body_digest`` is SHA-256 over the bytes the CRC covers (header[0..104)
    plus the payload), *not* the CRC itself.  Binding only a CRC32 was the
    S2-02 defect Gary reproduced: CRC32 is linear over GF(2) and 32 bits of
    freedom in the right place put it back to its old value, so an edited
    payload chained perfectly.  A SHA-256 over the content cannot be steered
    like that.
    """
    if len(prev) != 32:
        raise ValueError("prev hash must be 32 bytes")
    if len(body_digest) != 32:
        raise ValueError("body digest must be 32 bytes")
    return hashlib.sha256(prev + struct.pack("<Q", seq) + body_digest).digest()


def body_digest(headered) -> bytes:
    """SHA-256 of header[0..104) + payload: everything the CRC covers."""
    return hashlib.sha256(headered).digest()



def payload_sha(payload: bytes) -> bytes:
    return hashlib.sha256(payload).digest()


# ---------------------------------------------------------------------------
# record
# ---------------------------------------------------------------------------
def build_record(seq: int, t_board_ms: int, boot_count: int, t_host_ms: int,
                 src: int, kind: int, payload: bytes, prev_hash: bytes) -> bytes:
    """One record, header + payload.  The only place a record is made."""
    if not 0 <= seq <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("seq out of range")
    if src not in SRC_NAMES:
        raise ValueError("bad source %r" % (src,))
    if kind not in KIND_NAMES:
        raise ValueError("bad kind %r" % (kind,))
    if len(prev_hash) != 32:
        raise ValueError("prev hash must be 32 bytes")

    head = bytearray(HEADER_LEN)
    struct.pack_into("<I", head, O_MAGIC, MAGIC)
    head[O_VER] = VER
    head[O_FLAGS] = 0
    head[O_SRC] = src
    head[O_KIND] = kind
    struct.pack_into("<Q", head, O_SEQ, seq)
    struct.pack_into("<Q", head, O_TBOARD, t_board_ms)
    struct.pack_into("<I", head, O_BOOT, boot_count)
    struct.pack_into("<Q", head, O_THOST, t_host_ms)
    struct.pack_into("<I", head, O_PLEN, len(payload))
    head[O_SHA:O_SHA + 32] = payload_sha(payload)
    head[O_PREV:O_PREV + 32] = prev_hash

    # CRC covers the header up to (but not including) itself, plus the payload.
    # The chain binds SHA-256 of exactly those bytes: CRC32 alone is forgeable
    # (S2-02 defect), and the chain must not inherit that weakness.
    body = bytes(head[:O_CRC]) + payload
    c = crc32(body)
    struct.pack_into("<I", head, O_CRC, c)
    head[O_HASH:O_HASH + 32] = chain_step(prev_hash, seq, body_digest(body))
    return bytes(head) + payload


def parse_records(buf: bytes):
    """Structurally walk a card file -> (records, tail_problem).

    ``records`` comes back in file order regardless of seq order: ordering is a
    separate judgement (bb_verify), and mixing the two would make "deleted" and
    "reordered" impossible to tell apart.
    """
    out = []
    off = 0
    n = len(buf)
    while off < n:
        if n - off < HEADER_LEN:
            return out, {"off": off, "why": "header_truncated", "have": n - off}
        magic, ver, flags, src, kind = struct.unpack_from("<IBBBB", buf, off)
        seq, t_board = struct.unpack_from("<QQ", buf, off + O_SEQ)
        boot, = struct.unpack_from("<I", buf, off + O_BOOT)
        t_host, = struct.unpack_from("<Q", buf, off + O_THOST)
        plen, = struct.unpack_from("<I", buf, off + O_PLEN)
        if magic != MAGIC:
            return out, {"off": off, "why": "bad_magic", "magic": magic}
        if off + HEADER_LEN + plen > n:
            return out, {"off": off, "why": "payload_truncated",
                         "need": plen, "have": n - off - HEADER_LEN}
        payload = buf[off + HEADER_LEN:off + HEADER_LEN + plen]
        raw = buf[off:off + HEADER_LEN + plen]
        out.append(dict(
            off=off, magic=magic, ver=ver, flags=flags, src=src, kind=kind,
            seq=seq, t_board_ms=t_board, boot_count=boot, t_host_ms=t_host,
            payload_len=plen, sha=buf[off + O_SHA:off + O_SHA + 32],
            prev_hash=buf[off + O_PREV:off + O_PREV + 32],
            crc=struct.unpack_from("<I", buf, off + O_CRC)[0],
            rec_hash=buf[off + O_HASH:off + O_HASH + 32],
            body_digest=body_digest(bytes(buf[off:off + O_CRC]) + payload),
            payload=payload, raw=raw,
        ))
        off += HEADER_LEN + plen
    return out, None


# ---------------------------------------------------------------------------
# wire format
# ---------------------------------------------------------------------------
def encode_frame(msg_id: int, t_host_ms: int, src: int, kind: int,
                 frag_i: int, frag_n: int, chunk: bytes) -> bytes:
    if not 1 <= msg_id <= 0xFFFFFFFF:
        raise FrameError("msg_id out of range")
    if not 1 <= frag_n <= 255 or not 0 <= frag_i < frag_n:
        raise FrameError("bad fragment index")
    if len(chunk) > CHUNK:
        raise FrameError("chunk longer than %d" % CHUNK)
    line = ("BB1|%d|%d|%d|%d|%d|%d|%s\n" % (
        msg_id, t_host_ms, src, kind, frag_i, frag_n,
        base64.b64encode(chunk).decode("ascii"))).encode("ascii")
    if len(line) > MAX_LINE:
        raise FrameError("frame is %d bytes, limit %d" % (len(line), MAX_LINE))
    return line


def parse_frame(line: bytes) -> dict:
    """Wire line -> dict.  Anything unexpected is a FrameError.

    Strictness is the spec, not taste: a lenient parser is how a payload
    becomes a command.
    """
    if not line.endswith(b"\n"):
        raise FrameError("frame must end with LF")
    if len(line) > MAX_LINE:
        raise FrameError("frame is %d bytes, limit %d" % (len(line), MAX_LINE))
    parts = line[:-1].split(b"|")
    if len(parts) != 8:
        raise FrameError("want 8 fields, got %d" % len(parts))
    if parts[0] != b"BB1":
        raise FrameError("bad magic %r" % parts[0])
    try:
        msg_id, t_host, src, kind, frag_i, frag_n = (int(p) for p in parts[1:7])
    except ValueError:
        raise FrameError("non-numeric header field")
    if not 1 <= msg_id <= 0xFFFFFFFF:
        raise FrameError("msg_id out of range")
    if src not in SRC_NAMES or kind not in KIND_NAMES:
        raise FrameError("bad source/kind")
    if not 1 <= frag_n <= 255 or not 0 <= frag_i < frag_n:
        raise FrameError("bad fragment index")
    try:
        chunk = base64.b64decode(parts[7], validate=True)
    except (binascii.Error, ValueError):
        raise FrameError("bad base64")
    if len(chunk) > CHUNK:
        raise FrameError("chunk longer than %d" % CHUNK)
    return dict(msg_id=msg_id, t_host_ms=t_host, src=src, kind=kind,
                frag_i=frag_i, frag_n=frag_n, chunk=chunk)


def frames_for_payload(msg_id: int, t_host_ms: int, src: int, kind: int,
                       payload: bytes):
    """Split a payload into wire frames.  An empty payload gets one frame."""
    if not payload:
        return [encode_frame(msg_id, t_host_ms, src, kind, 0, 1, b"")]
    chunks = [payload[i:i + CHUNK] for i in range(0, len(payload), CHUNK)]
    n = len(chunks)
    return [encode_frame(msg_id, t_host_ms, src, kind, i, n, c)
            for i, c in enumerate(chunks)]


# ---------------------------------------------------------------------------
# the model
# ---------------------------------------------------------------------------
class Board:
    """Replays events and produces the card image.

    Events (the vector format, one JSON object per line):

      {"at": <board ms>, "boot": <count>}      the board starts a new boot
      {"at": <board ms>, "frame": "BB1|..."}   one wire line arrives

    ``at`` is the board's own clock.  The firmware does not get it from the
    Mac; it reads esp_timer.  The model takes it from the vector so the output
    bytes are fully determined -- that is what makes a vector a test.
    """

    def __init__(self):
        self.seq = 0
        self.boot = 0
        self.chain = bytes(32)
        self.out = bytearray()
        self.pending = {}      # msg_id -> dict(first_at, t_host, src, kind, n, parts)
        self.lost = 0

    def _emit(self, at_ms: int, src: int, kind: int, t_host_ms: int,
              payload: bytes):
        rec = build_record(self.seq, at_ms, self.boot, t_host_ms, src, kind,
                           payload, self.chain)
        self.out += rec
        self.chain = rec[O_HASH:O_HASH + 32]
        self.seq += 1
        return rec

    def boot_event(self, at_ms: int, boot: int):
        self.boot = boot
        self._emit(at_ms, SRC_SYS, KIND_BOOT, 0, b"")

    def _flush_lost(self, at_ms: int, msg_id: int):
        """Half a message is not a record: say so, and drop the fragments."""
        p = self.pending.pop(msg_id)
        have = len(p["parts"])
        payload = ("lost:%d:%d/%d" % (msg_id, have, p["n"])).encode("ascii")
        self.lost += 1
        self._emit(at_ms, SRC_SYS, KIND_FRAG_LOST, p["t_host"], payload)

    def frame(self, at_ms: int, line: bytes):
        f = parse_frame(line)
        msg_id = f["msg_id"]

        # A different message arriving while this one is incomplete means the
        # old one died: the transport is in-order per sender, so this cannot be
        # a reorder.
        for other in list(self.pending):
            if other != msg_id:
                self._flush_lost(at_ms, other)

        p = self.pending.get(msg_id)
        if p is None:
            p = dict(t_host=f["t_host_ms"], src=f["src"], kind=f["kind"],
                     n=f["frag_n"], parts={})
            self.pending[msg_id] = p
        elif p["n"] != f["frag_n"]:
            raise FrameError("fragment count changed within one message")

        p["parts"][f["frag_i"]] = f["chunk"]
        if len(p["parts"]) == p["n"]:
            payload = b"".join(p["parts"][i] for i in range(p["n"]))
            del self.pending[msg_id]
            self._emit(at_ms, p["src"], p["kind"], p["t_host"], payload)

    def finish(self, at_ms: int):
        """End of the event stream: whatever is still half-assembled is lost."""
        for msg_id in list(self.pending):
            self._flush_lost(at_ms, msg_id)

    def run(self, events, end_at_ms=None) -> bytes:
        last = 0
        for ev in events:
            at = int(ev.get("at", 0))
            last = max(last, at)
            if "boot" in ev:
                self.boot_event(at, int(ev["boot"]))
            elif "frame" in ev:
                line = ev["frame"]
                if isinstance(line, str):
                    line = line.encode("ascii")
                self.frame(at, line)
            else:
                raise ValueError("event needs 'boot' or 'frame': %r" % (ev,))
        self.finish(last if end_at_ms is None else end_at_ms)
        return bytes(self.out)

    def records(self):
        recs, tail = parse_records(bytes(self.out))
        if tail:
            raise AssertionError("model produced a malformed image: %r" % (tail,))
        return recs


def run_events(events, end_at_ms=None) -> bytes:
    return Board().run(events, end_at_ms=end_at_ms)


def load_events(path):
    events = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                events.append(json.loads(line))
    return events



