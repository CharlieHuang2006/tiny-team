"""Anchor the card format without asking the format's own code what it is.

Every other test compares the model to itself somewhere; this one builds one
record from the spec in 框架.md using nothing but ``struct`` and ``zlib``, and
demands the model produce the same bytes.  If the two ever disagree, the spec
and the model have drifted apart, and the vectors stop meaning anything.
"""
import hashlib
import os
import struct
import sys
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bb_model as M  # noqa: E402


def hand_built(seq, t_board, boot, t_host, src, kind, payload, prev):
    h = bytearray(140)
    struct.pack_into("<I", h, 0, 0x31524242)
    h[4] = 1
    h[5] = 0
    h[6] = src
    h[7] = kind
    struct.pack_into("<Q", h, 8, seq)
    struct.pack_into("<Q", h, 16, t_board)
    struct.pack_into("<I", h, 24, boot)
    struct.pack_into("<Q", h, 28, t_host)
    struct.pack_into("<I", h, 36, len(payload))
    h[40:72] = hashlib.sha256(payload).digest()
    h[72:104] = prev
    crc = zlib.crc32(bytes(h[:104]) + payload) & 0xFFFFFFFF
    struct.pack_into("<I", h, 104, crc)
    # rec_hash binds SHA-256 of the same bytes the CRC covers -- not the CRC,
    # which a forged header field can steer back into place (S2-02 defect).
    content = hashlib.sha256(bytes(h[:104]) + payload).digest()
    h[108:140] = hashlib.sha256(prev + struct.pack("<Q", seq) + content).digest()
    return bytes(h) + payload


class HandBuilt(unittest.TestCase):
    def test_layout_constants(self):
        self.assertEqual(M.HEADER_LEN, 140)
        self.assertEqual((M.O_MAGIC, M.O_SEQ, M.O_SHA, M.O_PREV, M.O_CRC,
                          M.O_HASH), (0, 8, 40, 72, 104, 108))
        self.assertEqual(M.MAGIC, 0x31524242)

    def test_one_record_matches_the_spec(self):
        payload = b"hello"
        got = M.build_record(0, 1000, 3, 1700000000000, M.SRC_MINITASK,
                             M.KIND_LINE, payload, bytes(32))
        self.assertEqual(got, hand_built(0, 1000, 3, 1700000000000, 1, 0,
                                         payload, bytes(32)))

    def test_second_record_chains_on_the_first(self):
        p1, p2 = b"a", b"bb"
        r1 = M.build_record(0, 10, 1, 100, 0, 0, p1, bytes(32))
        prev = r1[108:140]
        r2 = M.build_record(1, 20, 1, 200, 0, 0, p2, prev)
        self.assertEqual(r2, hand_built(1, 20, 1, 200, 0, 0, p2, prev))

    def test_empty_payload(self):
        got = M.build_record(0, 0, 0, 0, M.SRC_SYS, M.KIND_BOOT, b"", bytes(32))
        self.assertEqual(got, hand_built(0, 0, 0, 0, 3, 2, b"", bytes(32)))

    def test_frames_stay_inside_the_line_limit(self):
        payload = bytes(range(256)) * 4          # 1024 B -> 8 fragments
        frames = M.frames_for_payload(7, 1, 0, 0, payload)
        self.assertEqual(len(frames), 8)
        for f in frames:
            self.assertLessEqual(len(f), 240, f)
            self.assertTrue(f.endswith(b"\n"))


if __name__ == "__main__":
    unittest.main()
