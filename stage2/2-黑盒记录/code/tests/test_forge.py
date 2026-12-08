"""Gary's S2-02 rejection, as a test: a CRC32 is forgeable, so the chain must
not be built on one.

The attack, in three steps and with no randomness:

  1. change a byte in the payload (``verdict=FAIL`` -> ``verdict=PASS``) and
     recompute the ``sha256(payload)`` field, so the record is self-consistent;
  2. CRC32 is linear over GF(2), so flip bits in a header field the record does
     not otherwise care about (the high half of ``t_board_ms``) until the CRC
     comes back to its old value -- solved with Gaussian elimination, 32 bits
     is exactly enough;
  3. the record now has the old CRC, the old seq, the old prev_hash -- and only
     its *content* says otherwise.

If ``rec_hash`` binds only the CRC, every later record still chains and the
verifier says OK.  If it binds the content (SHA-256 over header+payload), the
edit breaks the chain at that record.

Before the fix in bb_model.py this test fails with "forged image verified".
"""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bb_model as M    # noqa: E402
import bb_verify as V   # noqa: E402

LINES = [
    b"[t][Atlas][S2-01 verdict=FAIL ....][done]",
    b"[t][Gary][accept? no....][done]",
    b"[t][ARGUS][ok....][done]",
]


def build_three():
    prev = b"\0" * 32
    raw = []
    for i, payload in enumerate(LINES):
        rec = M.build_record(i, 1000 + i, 1, 0, M.SRC_HEARTBEAT, M.KIND_LINE,
                             payload, prev)
        raw.append(bytearray(rec))
        prev = rec[M.O_HASH:M.O_HASH + 32]
    return raw


def _body(buf, payload):
    return bytes(buf[:M.O_CRC]) + payload


def forge_crc_into_tboard(rec):
    """Flip the top 32 bits of t_board_ms so the CRC returns to its value."""
    rec = bytearray(rec)
    old_crc = struct.unpack_from("<I", rec, M.O_CRC)[0]
    base = M.crc32(_body(rec, bytes(rec[M.O_PAYLOAD:])))
    target = base ^ old_crc

    field = M.O_TBOARD + 4
    cols = []
    for k in range(32):
        rr = bytearray(rec)
        rr[field + k // 8] ^= 1 << (k % 8)
        cols.append(M.crc32(_body(rr, bytes(rec[M.O_PAYLOAD:]))) ^ base)

    basis = {}
    for k in range(32):
        vec, comb = cols[k], 1 << k
        for b in range(31, -1, -1):
            if not vec >> b & 1:
                continue
            if b in basis:
                vec ^= basis[b][0]
                comb ^= basis[b][1]
            else:
                basis[b] = (vec, comb)
                break
    t, sol = target, 0
    for b in range(31, -1, -1):
        if t >> b & 1:
            t ^= basis[b][0]
            sol ^= basis[b][1]
    assert t == 0, "CRC32 columns are not independent here"
    for k in range(32):
        if sol >> k & 1:
            rec[field + k // 8] ^= 1 << (k % 8)
    assert M.crc32(_body(rec, bytes(rec[M.O_PAYLOAD:]))) == old_crc
    return rec


class Forge(unittest.TestCase):
    def test_crc_forged_edit_is_caught(self):
        recs = build_three()
        clean = b"".join(bytes(r) for r in recs)
        self.assertTrue(V.verify(clean)["ok"], "the clean image must verify first")

        rec = recs[0]
        plen = struct.unpack_from("<I", rec, M.O_PLEN)[0]
        new_payload = LINES[0].replace(b"verdict=FAIL", b"verdict=PASS")
        self.assertEqual(len(new_payload), plen, "the test payloads must match in length")

        rec = bytearray(rec)
        rec[M.O_PAYLOAD:M.O_PAYLOAD + plen] = new_payload
        rec[M.O_SHA:M.O_SHA + 32] = M.payload_sha(new_payload)
        rec = forge_crc_into_tboard(rec)

        old_crc = struct.unpack_from("<I", recs[0], M.O_CRC)[0]
        self.assertEqual(struct.unpack_from("<I", rec, M.O_CRC)[0], old_crc,
                         "the forgery must keep the CRC, or it is not the attack")

        recs[0] = rec
        forged = b"".join(bytes(r) for r in recs)
        res = V.verify(forged)
        self.assertFalse(res["ok"], "forged image verified: the chain only binds the CRC")
        self.assertEqual(res["first_break"]["type"], "tamper")
        self.assertEqual(res["first_break"]["seq"], 0)

    def test_crc_is_still_a_torn_write_check(self):
        """CRC keeps its job: it is the cheap 'this record was cut short' test."""
        recs = build_three()
        buf = bytearray(b"".join(bytes(r) for r in recs))
        buf[M.O_PAYLOAD] ^= 0x01            # one payload bit, nothing else
        res = V.verify(bytes(buf))
        self.assertFalse(res["ok"])
        self.assertEqual(res["first_break"]["type"], "tamper")


if __name__ == "__main__":
    unittest.main()
