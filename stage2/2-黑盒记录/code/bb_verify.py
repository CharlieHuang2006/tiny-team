"""bb_verify -- check a card image (or a bb_dump capture) without trusting it.

Checks run in this order, because the order decides which answer a damaged file
gets:

  1. structure   header truncated / payload truncated / bad magic
                 -> ``torn_tail``: the cable was pulled, or power died, while
                    one record was being written.  Everything before it still
                    verifies.
  2. per record  CRC32 over (header[0..104) + payload) and SHA-256(payload)
                 -> ``tamper`` at that record, unless it is the *last* record:
                    then ``torn_tail``, because a half-written last record is
                    the normal failure and calling it tampering hides that.
  3. order       seq must be strictly increasing and equal to its index
                 -> ``reordered`` (a seq went backwards) or ``deleted`` (a gap
                    with everything else in order).  Ordering is judged before
                    the chain: otherwise every deletion also looks like a
                    chain break and would be reported as tampering.
  4. chain       prev_hash == previous rec_hash and
                 rec_hash == SHA256(prev_hash || le64(seq) ||
                                    sha256(header[0..104) || payload))
                 -> ``tamper`` where the chain first differs.  Binding the
                    content (not the CRC) is what catches an edit whose CRC was
                    forged back into place (S2-02 defect: 32 bits of freedom in
                    a header field put a linear CRC32 back exactly).
  5. shadow      the Mac's own list of what it sent, compared in order
                 -> ``shadow_mismatch``.  The shadow is evidence about the Mac,
                    never about the card: a disagreement says "these two
                    disagree", and the card's chain decides which one moved.

A dump capture is the same bytes in another container.  ``bb_dump`` returns one
line per record:

    BBD|<seq>|<base64 of the whole record (header + payload)>\\n

so ``load_dump()`` reassembles the byte string and calls the same verifier.
"""
import argparse
import base64
import binascii
import hashlib
import json

import bb_model as M


def _crc_ok(rec) -> bool:
    body = rec["raw"][:M.O_CRC] + rec["payload"]
    return (M.crc32(body) == rec["crc"] and
            hashlib.sha256(rec["payload"]).digest() == rec["sha"])


def verify(buf: bytes, shadow=None, prev0=bytes(32), seq0=0) -> dict:
    """-> dict(ok, n, head, first_break, records).

    ``first_break`` is None or {"seq", "type", "detail"}; "seq" is the record
    the reader had reached (for a torn tail, the record that never finished).
    """
    recs, tail = M.parse_records(buf)

    res = dict(ok=False, n=len(recs), head=None, first_break=None,
               records=recs, tail_stop=tail)
    head = bytes(32)
    for r in recs:
        head = (r["rec_hash"] if _crc_ok(r)
                else M.chain_step(head, r["seq"], r["body_digest"]))
    res["head"] = head.hex()

    # 1. structural stop
    if tail is not None:
        if tail["why"] in ("header_truncated", "payload_truncated"):
            res["first_break"] = dict(seq=len(recs), type="torn_tail",
                                      detail=tail["why"], off=tail["off"])
        else:
            res["first_break"] = dict(seq=len(recs), type="tamper",
                                      detail="bad_magic at off %d" % tail["off"])
        return res

    # 2. self-consistency, with the last record treated as the torn one
    for i, r in enumerate(recs):
        if _crc_ok(r):
            continue
        last = (i == len(recs) - 1)
        res["first_break"] = dict(
            seq=r["seq"], type="torn_tail" if last else "tamper",
            detail="bad crc/sha at record %d" % i)
        return res

    # 3. order
    prev_seq = None
    for r in recs:
        if prev_seq is not None and r["seq"] <= prev_seq:
            res["first_break"] = dict(seq=r["seq"], type="reordered",
                                      detail="seq %d after %d" % (r["seq"], prev_seq))
            return res
        prev_seq = r["seq"]
    for i, r in enumerate(recs):
        if r["seq"] != seq0 + i:
            res["first_break"] = dict(seq=seq0 + i, type="deleted",
                                      detail="expected seq %d, found %d"
                                             % (seq0 + i, r["seq"]))
            return res

    # 4. chain.  prev0=None means "this buffer starts mid-chain": adopt the
    # first record's prev_hash instead of demanding zeros, which is what a
    # slice dumped from seq N legitimately looks like.
    prev_hash = recs[0]["prev_hash"] if (prev0 is None and recs) else prev0
    for r in recs:
        if r["prev_hash"] != prev_hash:
            res["first_break"] = dict(
                seq=r["seq"], type="tamper",
                detail="prev_hash does not match the record before it")
            return res
        want = M.chain_step(r["prev_hash"], r["seq"], r["body_digest"])
        if want != r["rec_hash"]:
            res["first_break"] = dict(
                seq=r["seq"], type="tamper",
                detail="rec_hash is not SHA256(prev||seq||sha256(content))")
            return res
        prev_hash = r["rec_hash"]

    # 5. shadow
    if shadow is not None:
        sent = [r for r in recs if r["kind"] == M.KIND_LINE]
        if len(sent) != len(shadow):
            res["first_break"] = dict(
                seq=min(len(sent), len(shadow)), type="shadow_mismatch",
                detail="card has %d line records, shadow has %d"
                       % (len(sent), len(shadow)))
            return res
        for i, (r, s) in enumerate(zip(sent, shadow)):
            if (r["src"] != int(s["src"]) or
                    r["t_host_ms"] != int(s["t_host"]) or
                    r["sha"].hex() != s["sha256"]):
                res["first_break"] = dict(
                    seq=r["seq"], type="shadow_mismatch",
                    detail="record %d differs from what the Mac sent" % i)
                return res

    res["ok"] = True
    return res


# ---------------------------------------------------------------------------
# containers: card file, dump capture, shadow
# ---------------------------------------------------------------------------
def load_card(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def load_dump(path: str) -> bytes:
    """BBD|<seq>|<i>|<n>|<b64> lines -> the byte string they came from."""
    out = bytearray()
    prev_seq = None
    next_i = 0
    with open(path, "r", encoding="ascii") as f:
        for ln, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            parts = line.split("|")
            if len(parts) != 5 or parts[0] != "BBD":
                raise ValueError("line %d: not a BBD line: %r" % (ln, line[:40]))
            seq, frag_i, frag_n = int(parts[1]), int(parts[2]), int(parts[3])
            if seq != prev_seq:
                if prev_seq is not None and seq < prev_seq:
                    raise ValueError("line %d: seq %d after %d" % (ln, seq, prev_seq))
                prev_seq, next_i = seq, 0
            if frag_i != next_i:
                raise ValueError("line %d: seq %d fragment %d, expected %d"
                                 % (ln, seq, frag_i, next_i))
            if not 0 <= frag_i < frag_n:
                raise ValueError("line %d: fragment %d of %d" % (ln, frag_i, frag_n))
            next_i += 1
            try:
                out += base64.b64decode(parts[4], validate=True)
            except (binascii.Error, ValueError):
                raise ValueError("line %d: bad base64" % ln)
    return bytes(out)


def load_shadow(path: str):
    entries = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            entries.append(json.loads(line))
    return entries


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="verify a black-box log image")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--card", help="the card file (bb.bin, possibly bb.001 ...)")
    g.add_argument("--dump", help="a bb_dump capture (BBD|seq|b64 lines)")
    ap.add_argument("--shadow", help="the Mac's shadow log (JSONL)")
    ap.add_argument("--json", action="store_true", help="machine-readable result")
    ap.add_argument("--records", type=int, default=0,
                    help="print the first N records")
    ap.add_argument("--start", type=int, default=0,
                    help="the seq the image starts at (a slice dumped from the "
                         "middle of a chain); implies \"this buffer carries no "
                         "zero prev_hash, adopt the first record's\"")
    args = ap.parse_args(argv)

    buf = load_card(args.card) if args.card else load_dump(args.dump)
    shadow = load_shadow(args.shadow) if args.shadow else None
    if args.start:
        res = verify(buf, shadow=shadow, prev0=None, seq0=args.start)
    else:
        res = verify(buf, shadow=shadow)


    if args.json:
        out = {k: res[k] for k in ("ok", "n", "head", "first_break", "tail_stop")}
        out["first_break"] = res["first_break"]
        print(json.dumps(out, indent=1, sort_keys=True))
    else:
        print("records   : %d" % res["n"])
        print("head      : %s" % res["head"])
        print("verdict   : %s" % ("OK" if res["ok"] else "BROKEN"))
        if res["first_break"]:
            b = res["first_break"]
            print("first break: seq %s  type %s  (%s)"
                  % (b.get("seq"), b.get("type"), b.get("detail")))
        if args.records:
            for r in res["records"][:args.records]:
                print("  seq %-6d src %-9s kind %-9s plen %-4d t_host %d  sha %s"
                      % (r["seq"], M.SRC_NAMES.get(r["src"], r["src"]),
                         M.KIND_NAMES.get(r["kind"], r["kind"]),
                         r["payload_len"], r["t_host_ms"], r["sha"].hex()[:16]))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())


