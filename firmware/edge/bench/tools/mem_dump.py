#!/usr/bin/env python3
"""Dump /chaos/mem.bin, the file the usb_mem lane appends to.

Plug the stick into the Mac and point this at <stick>/chaos/mem.bin.  Every
record is revalidated on its own (magic + CRC), so a run cut off mid-write
costs one row and never hides the rows before it.

  ./mem_dump.py /Volumes/TOSHIBA/chaos/mem.bin
  ./mem_dump.py mem.bin --csv > cells.csv

M2a adds the ledger: EVNT records share the same 128-byte slot, and the
records are chained, so the file can be checked end to end without trusting
the writer.

  ./mem_dump.py mem.bin --verify-chain        # N + head, exit 1 on a break
  ./mem_dump.py mem.bin --events              # the event table
  ./mem_dump.py mem.bin --pair                # which boundary opened each cell
  ./mem_dump.py --selftest                    # prove the checker can fail
"""
import argparse
import datetime
import hashlib
import os
import re
import struct
import sys
import time
import zlib

# magic, unit, nphase, phase, run, boots, T, [seed|pad0], then 13 floats
# (g diam drift errf err cut[6] h_closed h_open), ctrl_steps, crc,
# code[4] (donor unit/run/phase -- the spring this water came from), pad
CELL = struct.Struct("<IBBHHHHH" + "f" * 13 + "II4s48s")
assert CELL.size == 128, CELL.size

MAGIC = 0x4C4C4543  # 'CELL'
CRC_AT = 72         # offsetof(mem_cell_t, crc)


def crc_candidates(body: bytes):
    """esp_rom_crc32_le(0, buf, len) inverts at BOTH ends -- see
    components/esp_rom/patches/esp_rom_crc.c: `crc = ~crc; ... return ~crc;`
    -- so an initial value of 0 gives byte-for-byte zlib.crc32(body).

    Candidate 0 is therefore the firmware's own convention and the only one a
    record may be *written* with; a record using candidate 1 looks like a torn
    write to the ESP and is skipped without complaint.  The tolerant read is
    only for files produced elsewhere: it keeps a foreign-convention file
    legible instead of calling every slot corrupt."""
    return (zlib.crc32(body) & 0xFFFFFFFF,
            (zlib.crc32(body, 0xFFFFFFFF) ^ 0xFFFFFFFF) & 0xFFFFFFFF)


def fw_crc(body: bytes) -> int:
    """The one convention the firmware writes and accepts."""
    return zlib.crc32(body) & 0xFFFFFFFF


# ---------------------------------------------------------------------------
# ledger records (M2a): EVNT and KNWL share the 128-byte slot with CELL
# ---------------------------------------------------------------------------
# Mirrored field for field from bench/main/ledger.h.  The sizes are asserted
# because a silent four-byte shift here would make every host verdict about the
# chain wrong in a way that looks exactly like a firmware bug.
EVNT = struct.Struct("<IBBHQQI3f6f32sIBBBB24s")
KNWL = struct.Struct("<IBBBB16sQ32s60sI")
assert EVNT.size == 128, EVNT.size
assert KNWL.size == 128, KNWL.size

MAGIC_EVNT  = 0x544E5645  # 'EVNT'
MAGIC_KNWL  = 0x4C574E4B  # 'KNWL'
EVNT_CRC_AT = 96          # where the CRC lives
EVNT_CRC_LEN = 64         # what it covers: 0..63.  The chain at 64..95 is
                          # derived data -- hashing it would make the two checks
                          # circular (see ledger.h)
KNWL_CRC_AT = 124

# kind -- kept in step with LK_* in ledger.h
LK_NAMES = {0: "R1", 1: "R2", 2: "R3", 3: "R4", 4: "CELL", 5: "RUN_END",
            6: "MOUNT", 7: "CHAIN_FAIL", 8: "KSUPPRESS"}
LK_CELL = 4


def _unit(b: int) -> str:
    return chr(b) if 32 <= b < 127 else "?"


def decode(rec: bytes):
    """(kind, fields) for a live record, (None, None) for a dead slot.

    Strict on purpose: only the firmware's own CRC convention is accepted here,
    because this is the code that decides whether the chain is intact.  The
    tolerant read in load() exists for foreign files; using it here would bless
    records the board itself is going to skip.
    """
    if len(rec) != 128:
        return None, None
    magic = struct.unpack_from("<I", rec, 0)[0]

    if magic == MAGIC:
        f = CELL.unpack(rec)
        if f[22] != fw_crc(rec[:CRC_AT]):
            return None, None
        return "cell", dict(crc=f[22], unit=_unit(f[1]), nphase=f[2],
                            phase=f[3], run=f[4], boots=f[5], T=f[6])
    if magic == MAGIC_EVNT:
        f = EVNT.unpack(rec)
        if f[17] != fw_crc(rec[:EVNT_CRC_LEN]):
            return None, None
        return "evnt", dict(crc=f[17], unit=_unit(f[1]), rule=f[2], flags=f[3],
                            seq=f[4], uptime_us=f[5], window_ms=f[6],
                            a=f[7], b=f[8], c=f[9], thresh=list(f[10:16]),
                            chain=f[16], kind=f[18], sev=f[19], deg=f[20],
                            lz_dfn=f[21])
    if magic == MAGIC_KNWL:
        f = KNWL.unpack(rec)
        if f[9] != fw_crc(rec[:KNWL_CRC_AT]):
            return None, None
        return "knwl", dict(crc=f[9], ver=f[1], family=_unit(f[2]), conf=f[3],
                            kind=f[4], pattern=f[5], expires=f[6],
                            source=f[7].rstrip(b"\0").decode("utf-8", "replace"),
                            note=f[8].rstrip(b"\0").decode("utf-8", "replace"))
    return None, None


def segment_key(path: str):
    """mem.bin first, then mem.001, mem.002, ... in numeric order.

    Plain lexicographic sorting puts "mem.001" before "mem.bin", which would
    reverse the chain: the segment without a suffix is the one the firmware
    creates first, so it has to come first here too.
    """
    name = os.path.basename(path)
    if name == "mem.bin":
        return (0, 0, path)
    m = re.fullmatch(r"mem\.(\d+)", name)
    if m:
        return (1, int(m.group(1)), path)
    return (2, 0, path)


def iter_slots(raw: bytes, path: str = "<memory>"):
    """(k, kind, fields, path, offset) over one file's slots.

    k counts valid records only, because scan_locked() does `continue` on a
    dead slot without advancing s_seq -- a torn write in the middle therefore
    leaves the chain untouched, and a host that counted it would disagree with
    the board about every file that was ever cut off mid-write.
    """
    k = 0
    for off in range(0, len(raw) - 127, 128):
        kind, d = decode(raw[off:off + 128])
        if kind is None:
            continue
        yield k, kind, d, path, off
        k += 1


def iter_records(paths):
    """(k, kind, fields, path, offset) across segments, in chain order."""
    for path in sorted(paths, key=segment_key):
        try:
            raw = open(path, "rb").read()
        except OSError as exc:
            sys.exit(f"cannot read {path}: {exc}")
        if len(raw) % 128:
            print(f"note: {path}: {len(raw) % 128} trailing bytes (torn last write)",
                  file=sys.stderr)
        for rec in iter_slots(raw, path):
            yield rec


def load(path, strict=False):
    try:
        raw = open(path, "rb").read()
    except OSError as exc:
        sys.exit(f"cannot read {path}: {exc}")
    if len(raw) % 128:
        print(f"note: {len(raw) % 128} trailing bytes (torn last write)", file=sys.stderr)
    cells, dead = [], 0
    for off in range(0, len(raw) - 127, 128):
        f = CELL.unpack_from(raw, off)
        if f[0] != MAGIC:
            # Not a cell -- but it may be a live EVNT/KNWL, which is a normal
            # member of this stream and not a dead slot.  Calling those "dead"
            # would report damage on a file that is perfectly intact.
            kind, _ = decode(raw[off:off + 128])
            if kind in ("evnt", "knwl"):
                continue
            dead += 1
            continue
        body = raw[off:off + CRC_AT]
        # strict == the way the ESP itself reads: only the firmware convention
        # passes.  Use it to check a file this Mac wrote, because the tolerant
        # read would happily bless a record the board is going to skip.
        ok = f[22] == fw_crc(body) if strict else f[22] in crc_candidates(body)
        if not ok:
            dead += 1
            continue
        cells.append(dict(unit=chr(f[1]) if 32 <= f[1] < 127 else "?",
                          nphase=f[2], phase=f[3], run=f[4], boots=f[5], T=f[6],
                          seed=f[7] & 0xFF,
                          g=f[8], diam=f[9], drift=f[10], errf=f[11], err=f[12],
                          cut=list(f[13:19]), h_closed=f[19], h_open=f[20],
                          steps=f[21], code=list(f[23])))
    return cells, dead


# ---------------------------------------------------------------------------
# chain: chain_k = SHA256(chain_{k-1} || le64(k) || le32(crc_k))
# ---------------------------------------------------------------------------
def chain_step(prev: bytes, seq: int, rec_crc: int) -> bytes:
    return hashlib.sha256(prev + struct.pack("<Q", seq) +
                          struct.pack("<I", rec_crc)).digest()


def replay(records):
    """(n, head, break) after folding the chain over `records`.

    A CELL carries no chain field: its crc is folded in at its position, so an
    edited byte inside a cell shifts every later head but cannot be seen in the
    cell itself.  An EVNT *does* store the head that follows it, which is what
    lets a break be pinned to one record instead of to "somewhere before the
    end".
    """
    chain = bytes(32)
    brk = None
    n = 0

    for k, kind, d, path, off in records:
        nxt = chain_step(chain, k, d["crc"])

        if kind == "evnt":
            if d["seq"] != k and brk is None:
                brk = (k, path, off, f"seq {d['seq']} but this is record {k}")
            elif d["chain"] != nxt and brk is None:
                brk = (k, path, off, "chain mismatch")
        chain = nxt
        n += 1

    return n, chain, brk


def _mk_cell(k: int, run: int, phase: int) -> bytes:
    f = [0] * 25
    f[0], f[1], f[2] = MAGIC, ord("B"), 4
    f[3], f[4], f[5], f[6], f[7] = phase, run, 1, 1, 0
    f[23], f[24] = b"\0" * 4, b"\0" * 48
    raw = bytearray(CELL.pack(*f))
    struct.pack_into("<I", raw, CRC_AT, fw_crc(bytes(raw[:CRC_AT])))
    return bytes(raw)


def _mk_evnt(k: int, kind: int, seq=None) -> bytes:
    f = [0] * 23
    f[0], f[1] = MAGIC_EVNT, ord("B")
    f[2] = (kind + 1) if kind < 4 else 0    # rule 1..4 for rule events
    f[4] = k if seq is None else seq
    f[6] = 5000
    f[16] = b"\0" * 32                      # chain, filled in by the caller
    f[18], f[19] = kind, 1
    f[22] = b"\0" * 24
    raw = bytearray(EVNT.pack(*f))
    struct.pack_into("<I", raw, EVNT_CRC_AT, fw_crc(bytes(raw[:EVNT_CRC_LEN])))
    return bytes(raw)


def selftest() -> int:
    """Build 200 records, tamper with two, and prove where the chain breaks.

    The tampering keeps each record self-consistent (content changed, CRC
    recomputed), because that is the interesting case: a broken CRC is caught
    by decode() and merely costs one slot, while a *plausible* edit is what the
    chain exists to catch.  Editing CELL k=100 can only be seen at the next
    EVNT -- which is exactly why EVNT records store the head at all.
    """
    raws = []
    chain = bytes(32)

    for k in range(200):
        if k % 2 == 0:
            raw = _mk_cell(k, k // 8, k % 4)
            chain = chain_step(chain, k, struct.unpack_from("<I", raw, CRC_AT)[0])
        else:
            raw = _mk_evnt(k, k % 4)
            crc = struct.unpack_from("<I", raw, EVNT_CRC_AT)[0]
            chain = chain_step(chain, k, crc)
            raw = bytearray(raw)
            raw[64:96] = chain
            raw = bytes(raw)
        raws.append(raw)

    n, head, brk = replay(iter_slots(b"".join(raws), "<selftest>"))
    assert n == 200 and brk is None, (n, brk)
    print(f"selftest: 200 records OK  head={head.hex()}")

    def reseal(i, patch):
        bad = list(raws)
        rec = bytearray(bad[i])
        patch(rec)
        if i % 2 == 0:
            struct.pack_into("<I", rec, CRC_AT, fw_crc(bytes(rec[:CRC_AT])))
        else:
            struct.pack_into("<I", rec, EVNT_CRC_AT,
                             fw_crc(bytes(rec[:EVNT_CRC_LEN])))
        bad[i] = bytes(rec)
        return replay(iter_slots(b"".join(bad), "<selftest>"))

    # A cell edited to stay self-consistent: the next EVNT's stored head no
    # longer matches, so the break is reported one record later.
    _n, _h, brk = reseal(100, lambda r: struct.pack_into("<f", r, 16, 9.5))
    assert brk and brk[0] == 101, brk
    print(f"selftest: tampered k=100 (CELL) -> BROKEN at k={brk[0]}: {brk[3]} (expected)")

    # An event edited the same way: its own stored head gives it away at once.
    _n, _h, brk = reseal(101, lambda r: struct.pack_into("<f", r, 28, 7.25))
    assert brk and brk[0] == 101, brk
    print(f"selftest: tampered k=101 (EVNT) -> BROKEN at k={brk[0]}: {brk[3]} (expected)")

    return 0


# ---------------------------------------------------------------------------
# --add-knwl: the only writer on this side of the cable
# ---------------------------------------------------------------------------
FAMILIES = {"deg": "D", "rate": "R", "novel": "N", "silent": "S"}


def knwl_record(family: str, kind: int, expires_unix: int, rule: int,
                deg_max: int, source: str, note: str) -> bytes:
    """One entry.  conf is 100 because a hand-written entry is a decision, not a
    measurement -- the number it really means is "the author was sure"."""
    f = [0] * 10
    f[0] = MAGIC_KNWL
    f[1] = 1
    f[2] = ord(FAMILIES.get(family.lower(), (family[:1].upper() or "?")))
    f[3] = 100
    f[4] = kind
    pat = bytearray(16)
    pat[0] = rule & 0xFF
    pat[1] = deg_max & 0xFF
    f[5] = bytes(pat)
    f[6] = expires_unix
    f[7] = source.encode()[:32].ljust(32, b"\0")
    f[8] = note.encode()[:60].ljust(60, b"\0")
    raw = bytearray(KNWL.pack(*f))
    struct.pack_into("<I", raw, KNWL_CRC_AT, fw_crc(bytes(raw[:KNWL_CRC_AT])))
    return bytes(raw)


def add_knwl(args) -> int:
    if len(args.path) != 1:
        print("--add-knwl appends to exactly one file", file=sys.stderr)
        return 1

    path = args.path[0]
    family, kind_s, exp_s = args.add_knwl

    try:
        kind = int(kind_s)
    except ValueError:
        print(f"KIND must be 0..4, got {kind_s!r}", file=sys.stderr)
        return 1
    if not 0 <= kind <= 4:
        print(f"KIND must be 0..4 (R1..R4, or 4 = blanket deg), got {kind}",
              file=sys.stderr)
        return 1

    # The file has to be intact *before* anything is appended: adding to a
    # broken chain would make the break look like it happened at our entry.
    n, head, brk = replay(iter_records([path]))
    if brk is not None:
        print(f"chain BROKEN at k={brk[0]} ({brk[1]}): refusing to append",
              file=sys.stderr)
        return 1

    if exp_s.lower() in ("never", "0"):
        expires = 0
        exp_shown = "never"
    else:
        try:
            expires = int(datetime.datetime.strptime(exp_s, "%Y-%m-%d")
                          .replace(tzinfo=datetime.timezone.utc).timestamp())
        except ValueError:
            print(f"EXPIRES must be YYYY-MM-DD or 'never', got {exp_s!r}",
                  file=sys.stderr)
            return 1
        if expires <= int(time.time()):
            print(f"expired, refusing to write ({exp_s} is in the past)",
                  file=sys.stderr)
            return 1
        exp_shown = exp_s

    raw = knwl_record(family, kind, expires, args.rule, args.deg_max,
                      args.source, args.note)
    nxt = chain_step(head, n, struct.unpack_from("<I", raw, KNWL_CRC_AT)[0])

    print(f"append k={n}  KNWL family={FAMILIES.get(family.lower(), family)} "
          f"kind={kind} rule={args.rule} deg<={args.deg_max} "
          f"expires={exp_shown}")
    print(f"  source {args.source!r}  note {args.note!r}")
    print(f"  new head {nxt.hex()}")

    if args.dry_run:
        print("  (dry run: nothing written)")
        return 0

    with open(path, "ab") as f:
        f.write(raw)
    print(f"  appended 128 bytes to {path}")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="*",
                    help="mem.bin, or a list of segments (any order: mem.bin "
                         "always comes first, then mem.001, mem.002, ...)")
    ap.add_argument("--csv", action="store_true")
    ap.add_argument("--strict", action="store_true",
                    help="accept only the firmware's CRC convention, i.e. read "
                         "the way the ESP will")
    ap.add_argument("--verify-chain", action="store_true",
                    help="replay the SHA-256 chain; print N and head, exit 1 on a break")
    ap.add_argument("--expect-head", metavar="HEX",
                    help="with --verify-chain: fail unless the head matches this hex")
    ap.add_argument("--events", action="store_true",
                    help="print the EVNT records only")
    ap.add_argument("--pair", action="store_true",
                    help="pair each CELL with the LK_CELL boundary that opened it")
    ap.add_argument("--selftest", action="store_true",
                    help="tamper with a synthetic 200-record file and prove the "
                         "checker reports the break")
    ap.add_argument("--add-knwl", nargs=3, metavar=("FAMILY", "KIND", "EXPIRES"),
                    help="append a knowledge entry and advance the chain: family "
                         "(deg|rate|novel|silent), target KIND (0..3 = R1..R4, "
                         "4 = blanket deg ceiling), EXPIRES as YYYY-MM-DD or "
                         "'never'.  An entry already past its expiry is refused")
    ap.add_argument("--rule", type=int, default=0,
                    help="with --add-knwl: rule id to match (0 = any)")
    ap.add_argument("--deg-max", type=int, default=76,
                    help="with --add-knwl: deg ceiling 0..255 (default 76 = 30%%)")
    ap.add_argument("--source", default="host",
                    help="with --add-knwl: who wrote this entry")
    ap.add_argument("--note", default="",
                    help="with --add-knwl: free text, 60 bytes")
    ap.add_argument("--dry-run", action="store_true",
                    help="with --add-knwl: print what would be written")
    args = ap.parse_args()

    if args.selftest:
        sys.exit(selftest())

    if args.add_knwl:
        sys.exit(add_knwl(args))

    if not args.path:
        ap.error("a PATH is required unless --selftest is given")

    if args.verify_chain:
        n, head, brk = replay(iter_records(args.path))
        if brk is None:
            print(f"chain OK  N={n}  head={head.hex()}")
            if args.expect_head and args.expect_head.lower() != head.hex():
                print(f"expected head {args.expect_head}, got {head.hex()}",
                      file=sys.stderr)
                sys.exit(1)
        else:
            k, path, off, why = brk
            print(f"chain BROKEN at k={k} ({path} offset {off}): {why}",
                  file=sys.stderr)
            print(f"  N={n}  head={head.hex()}", file=sys.stderr)
            sys.exit(1)
        return

    if args.events:
        # Stated in the output itself, because this is the file people will
        # still be reading a year from now: a suppressed event records that an
        # entry expected it.  It is a filter on alarms, never evidence that the
        # ternary code is an intrinsic property of anything.
        print("# suppression is a filter on alarms, not evidence about the code:")
        print("# kind=KSUPPRESS/sev=0 says an entry expected this event, nothing more.")
        rows = 0
        for k, kind, d, _p, _o in iter_records(args.path):
            if kind != "evnt":
                continue
            rows += 1
            th = " ".join(f"{v:.3g}" for v in d["thresh"])
            print(f"{k:6d} {d['seq']:6d} {LK_NAMES.get(d['kind'], d['kind']):<10} "
                  f"unit={d['unit']} sev={d['sev']} deg={d['deg']:3d} "
                  f"lz_dfn={d['lz_dfn']} rule={d['rule']} win={d['window_ms']}ms "
                  f"a={d['a']:.4f} b={d['b']:.4f} c={d['c']:.4f} "
                  f"th=[{th}] flags=0x{d['flags']:04x}")
        if rows == 0:
            print("no events", file=sys.stderr)
        return

    if args.pair:
        recs = list(iter_records(args.path))
        bnd = [i for i, (_k, kind, d, _p, _o) in enumerate(recs)
               if kind == "evnt" and d["kind"] == LK_CELL]
        rows = 0

        for i, (k, kind, d, _p, _o) in enumerate(recs):
            if kind != "cell":
                continue

            prev = None
            for bi in bnd:
                if bi >= i:
                    break
                prev = bi

            if prev is None:
                # A cell with no boundary before it is a file that predates the
                # EVNT writer, or a lost record.  Say so; never skip silently.
                print(f"no boundary   cell k={k} run={d['run']} ph={d['phase']}")
                rows += 1
                continue

            bd  = recs[prev][2]
            run = int(bd["c"])
            ph  = int(bd["a"])
            nxt = next((recs[bi][2] for bi in bnd if bi > prev), None)
            delta = ("-" if nxt is None
                     else f"{(nxt['uptime_us'] - bd['uptime_us']) / 1e6:.1f}s")
            flag = "" if (run == d["run"] and ph == d["phase"]) else \
                   f"  MISMATCH boundary says run {run} ph {ph}"
            print(f"run {run:4d} ph {d['phase']:2d} cell k={k:6d} "
                  f"boundary ph={ph:2d} dt={delta:>7}{flag}")
            rows += 1

        if rows == 0:
            print("no cells", file=sys.stderr)
        return

    cells, dead = load(args.path[0], strict=args.strict)
    if not cells:
        sys.exit(f"no valid cells in {', '.join(args.path)} ({dead} dead slots)")

    if args.csv:
        print("unit,run,boots,phase,nphase,T,g,diam,drift,err,errf,"
              "cut0,cut1,cut2,cut3,cut4,cut5,h_closed,h_open,steps,"
              "seed,from_unit,from_run,from_phase")
        for c in cells:
            print(",".join([c["unit"], str(c["run"]), str(c["boots"]),
                            str(c["phase"]), str(c["nphase"]), str(c["T"]),
                            f"{c['g']:.3f}", f"{c['diam']:.4f}", f"{c['drift']:.4f}",
                            f"{c['err']:.4f}", f"{c['errf']:.4f}",
                            *[f"{v:.3f}" for v in c["cut"]],
                            f"{c['h_closed']:.4f}", f"{c['h_open']:.4f}",
                            str(c["steps"]), str(c["seed"]),
                            *[str(v) for v in c["code"][:3]]]))
        return

    print(f"{len(cells)} cells, {dead} dead slots   ({', '.join(args.path)})\n")
    hdr = f"{'unit':>4} {'run':>4} {'boot':>5} {'ph':>3} {'T':>5} {'g':>5} " \
          f"{'diam':>7} {'drift':>7} {'err':>7} {'errf':>7} {'steps':>7} " \
          f"{'water':>7}  cut"
    print(hdr)
    print("-" * len(hdr))
    for c in cells:
        cut = " ".join(f"{v:6.2f}" for v in c["cut"])
        if c["seed"]:
            d = c["code"]
            src = f"{chr(d[0]) if 32 <= d[0] < 127 else '?'}/{d[1]}/{d[2]}"
        else:
            src = "cold"
        print(f"{c['unit']:>4} {c['run']:>4} {c['boots']:>5} {c['phase']:>3} "
              f"{c['T']:>5} {c['g']:>5.2f} {c['diam']:>7.4f} {c['drift']:>7.4f} "
              f"{c['err']:>7.4f} {c['errf']:>7.4f} {c['steps']:>7} "
              f"{src:>7}  {cut}")

    best = min((c for c in cells if c["errf"] > 0), key=lambda c: c["errf"], default=None)
    if best:
        print(f"\nsharpest memory: unit {best['unit']} run {best['run']} "
              f"ph {best['phase']} T={best['T']} errf={best['errf']:.4f}")
        print("  cut " + " ".join(f"{v:6.2f}" for v in best["cut"]))
        print("  this is the partition the SEED option would hand to the next run")


if __name__ == "__main__":
    main()
