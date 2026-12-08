"""The card format and the wire format, pinned at the byte level."""
import hashlib
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import judge_model as J  # noqa: E402


class Library(unittest.TestCase):
    def setUp(self):
        self.entries = [
            (2, 0, J.NORM_EXACT, J.out_hash(J.NORM_EXACT, b"b")),
            (1, 1, J.NORM_RSTRIP, J.out_hash(J.NORM_RSTRIP, b"a\n")),
            (1, 0, J.NORM_EXACT, J.out_hash(J.NORM_EXACT, b"a")),
        ]
        self.lib = J.pack_library(self.entries)

    def test_sorted_and_counted(self):
        self.assertEqual(J.lib_count(self.lib), 3)
        keys = [(J.entry_at(self.lib, i)["task"], J.entry_at(self.lib, i)["case"])
                for i in range(3)]
        self.assertEqual(keys, [(1, 0), (1, 1), (2, 0)])
        self.assertEqual(len(self.lib), J.LIB_HEADER + 3 * J.ENTRY_LEN)

    def test_header_layout(self):
        magic, ver, count = struct.unpack_from("<IB3xI", self.lib, 0)
        self.assertEqual((magic, ver, count), (J.LIB_MAGIC, J.LIB_VER, 3))

    def test_lookup_finds_every_entry(self):
        for task, case, kind, sha in self.entries:
            e = J.lookup(self.lib, task, case)
            self.assertIsNotNone(e, (task, case))
            self.assertEqual(e["sha"], sha)

    def test_lookup_misses_cleanly(self):
        self.assertIsNone(J.lookup(self.lib, 1, 2))
        self.assertIsNone(J.lookup(self.lib, 3, 0))
        self.assertIsNone(J.lookup(self.lib, 0, 0))

    def test_manifest_digest_matches_the_file(self):
        man = J.manifest_bytes(self.lib)
        self.assertEqual(len(man), J.MAN_LEN)
        magic, ver, count = struct.unpack_from("<IB3xI", man, 0)
        self.assertEqual((magic, ver, count), (J.MAN_MAGIC, J.LIB_VER, 3))
        self.assertEqual(man[12:44], hashlib.sha256(self.lib).digest())
        self.assertEqual(struct.unpack_from("<I", man, 44)[0], J.crc32(man[:44]))

    def test_duplicate_case_is_refused(self):
        with self.assertRaises(ValueError):
            J.pack_library(self.entries + [(1, 0, J.NORM_EXACT, bytes(32))])

    def test_truncated_library_is_refused(self):
        with self.assertRaises(ValueError):
            J.lib_count(self.lib[:-1])


class Normalise(unittest.TestCase):
    def test_exact_is_exact(self):
        self.assertEqual(J.normalize(J.NORM_EXACT, b"a \n"), b"a \n")

    def test_rstrip_lines_strips_and_drops_trailing_blanks(self):
        self.assertEqual(J.normalize(J.NORM_RSTRIP, b"a  \r\nb\t\n\n\n"), b"a\nb")

    def test_rstrip_lines_keeps_interior_blank_lines(self):
        self.assertEqual(J.normalize(J.NORM_RSTRIP, b"a\n\nb\n"), b"a\n\nb")

    def test_rstrip_lines_does_not_touch_content(self):
        self.assertNotEqual(J.normalize(J.NORM_RSTRIP, b"a b\n"),
                            J.normalize(J.NORM_RSTRIP, b"ab\n"))


class Wire(unittest.TestCase):
    def test_request_and_fragments_fit_the_line_limit(self):
        data = bytes(range(256)) * 2
        frames = J.frames_for_submission(7, 1, 2, data)
        for f in frames:
            self.assertLessEqual(len(f), J.MAX_LINE)
        self.assertEqual(J.parse(frames[0])["t"], "ASQ")
        chunks = [J.parse(f)["chunk"] for f in frames if J.parse(f)["t"] == "AS1"]
        self.assertEqual(b"".join(chunks), data)

    def test_empty_submission_is_header_only(self):
        frames = J.frames_for_submission(8, 1, 0, b"")
        self.assertEqual(len(frames), 1)
        self.assertEqual(J.parse(frames[0])["length"], 0)

    def test_parser_rejects_malformed(self):
        cases = [
            b"ASQ|1|1|0|3|abc",                      # no LF
            b"ASQ|1|1|0|3\n",                        # 5 fields
            b"AS1|1|0|1|***\n",                      # bad base64
            b"AS1|1|0|1|" + b"A" * 200 + b"\n",      # chunk too long
            b"ASR|1|1|0|MAYBE|" + b"00" * 32 + b"|B\n",
            b"ASR|1|1|0|PASS|00|B\n",                # short digest
            b"ASR|1|1|0|PASS|" + b"00" * 32 + b"|X\n",
            b"XXX|1\n",
        ]
        for line in cases:
            with self.assertRaises(J.FrameError, msg=line[:40]):
                J.parse(line)

    def test_reply_has_no_expected_hash(self):
        line = J.reply_frame(1, 1, 0, J.VERDICT_PASS, bytes(32), "B")
        self.assertEqual(line.count(b"|"), 6)
        self.assertNotIn(b"expected", line.lower())


if __name__ == "__main__":
    unittest.main()
