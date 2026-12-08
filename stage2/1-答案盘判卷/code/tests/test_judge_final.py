"""S2-07: the final judgement frame, the record payload, the receipt, the dedup
table and the spoof rule.

Every test here runs a real path through judge_final_model -- nothing greps a
source file (L01).  The same cases are replayed against the C twin by
tools/test_judge_final.c, so "the Mac and the board agree" is checked twice.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import judge_final_model as F  # noqa: E402

H = bytes(range(32))          # a got_sha that is easy to recognise
HX = H.hex()


class Build(unittest.TestCase):
    def test_line_shape(self):
        line = F.build_final(1000, 1, 2, "PASS", "PASS", "PASS", H)
        self.assertEqual(line,
                         ("ASF|1000|1|2|PASS|PASS|PASS|%s\n" % HX).encode())

    def test_missing_judge_is_a_dash(self):
        line = F.build_final(7, 3, 0, "-", "FAIL", "ERROR", H)
        self.assertIn(b"|ASF|7|3|0|-|FAIL|ERROR|", b"|" + line)

    def test_one_absent_but_final_not_error_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.build_final(7, 3, 0, "-", "FAIL", "FAIL", H)

    def test_both_absent_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.build_final(7, 3, 0, "-", "-", "ERROR", H)

    def test_both_present_but_final_error_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.build_final(7, 3, 0, "PASS", "PASS", "ERROR", H)

    def test_mismatch_is_a_final(self):
        line = F.build_final(9, 1, 1, "PASS", "FAIL", "JUDGE_MISMATCH", H)
        self.assertTrue(line.startswith(b"ASF|9|1|1|PASS|FAIL|JUDGE_MISMATCH|"))

    def test_bad_verdict_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.build_final(1, 1, 1, "PAS", "PASS", "PASS", H)

    def test_short_hash_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.build_final(1, 1, 1, "PASS", "PASS", "PASS", b"\x01" * 31)


class Parse(unittest.TestCase):
    def test_round_trip(self):
        rec = F.parse_final(F.build_final(1000, 5, 3, "FAIL", "FAIL", "FAIL", H))
        self.assertEqual((rec["req"], rec["task"], rec["case"]), (1000, 5, 3))
        self.assertEqual(rec["final"], "FAIL")
        self.assertEqual(rec["got_sha"], H)

    def test_no_lf_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.parse_final(b"ASF|1|1|1|PASS|PASS|PASS|" + HX.encode())

    def test_extra_field_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.parse_final(b"ASF|1|1|1|PASS|PASS|PASS|" + HX.encode() + b"|x\n")

    def test_uppercase_hash_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.parse_final(b"ASF|1|1|1|PASS|PASS|PASS|" + HX.upper().encode() + b"\n")

    def test_leading_zero_is_refused(self):
        with self.assertRaises(F.FrameError):
            F.parse_final(b"ASF|007|1|1|PASS|PASS|PASS|" + HX.encode() + b"\n")

    def test_payload_round_trip(self):
        rec = F.parse_final(F.build_final(4, 2, 1, "-", "PASS", "ERROR", H))
        pay = F.final_payload(rec)
        self.assertEqual(pay, ("4|2|1|-|PASS|ERROR|%s" % HX).encode())
        self.assertEqual(F.parse_payload(pay), rec)


class Receipt(unittest.TestCase):
    def test_seq(self):
        self.assertEqual(F.receipt_frame(11, 9876), b"ASFR|11|9876\n")
        self.assertEqual(F.parse_receipt(b"ASFR|11|9876\n"),
                         dict(req=11, seq=9876))

    def test_no_record_is_dash_not_zero(self):
        rec = F.parse_receipt(F.receipt_frame(11, None))
        self.assertIsNone(rec["seq"])
        self.assertEqual(F.receipt_frame(11, None), b"ASFR|11|-\n")

    def test_other_frames_are_refused(self):
        for bad in (b"ASF|1|1|1|PASS|PASS|PASS|" + HX.encode() + b"\n",
                    b"ASFR|1\n", b"ASFR|x|1\n", b"ASR|1|2|3|PASS|" + HX.encode() + b"|A\n"):
            with self.assertRaises(F.FrameError):
                F.parse_receipt(bad)


class Spoof(unittest.TestCase):
    def test_final_and_receipt_are_spoof(self):
        self.assertTrue(F.is_console_spoof("ASF|1|1|1|PASS|PASS|PASS|" + HX))
        self.assertTrue(F.is_console_spoof("ASFR|1|1"))

    def test_normal_judge_frames_are_not(self):
        for ok in ("ASQ|1|1|1|5|" + HX, "AS1|1|0|1|QQ==", "ASR|1|1|1|PASS|"
                   + HX + "|A", "ASS|1|48|" + HX):
            self.assertFalse(F.is_console_spoof(ok))


class DedupTable(unittest.TestCase):
    def test_second_copy_is_not_written(self):
        d = F.Dedup()
        self.assertIsNone(d.lookup(42))
        d.put(42, 5000)
        self.assertEqual(d.lookup(42), 5000)

    def test_history_eviction(self):
        d = F.Dedup(slots=4)
        for i in range(4):
            d.put(100 + i, 1)
        self.assertEqual(d.lookup(100), 1)
        d.put(200, 2)             # evicts 100
        self.assertIsNone(d.lookup(100))
        self.assertEqual(d.lookup(200), 2)


if __name__ == "__main__":
    unittest.main()
