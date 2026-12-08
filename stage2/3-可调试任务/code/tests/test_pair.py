import hashlib
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import task_pair  # noqa: E402
from bank import tasks as bank  # noqa: E402

H1 = "1" * 64
H2 = "2" * 64
RUN = "0123456789abcdef"


class PairRule(unittest.TestCase):
    def test_same_verdict_and_got_is_that_verdict(self):
        self.assertEqual(task_pair.pair("PASS", "PASS", H1, H1), "PASS")
        self.assertEqual(task_pair.pair("FAIL", "FAIL", H1, H1), "FAIL")

    def test_verdict_difference_is_mismatch(self):
        self.assertEqual(task_pair.pair("PASS", "FAIL", H1, H1),
                         task_pair.MISMATCH)

    def test_got_difference_with_same_verdict_is_mismatch(self):
        # S2-10's whole point on the wire: same PASS, different bytes.
        self.assertEqual(task_pair.pair("PASS", "PASS", H1, H2),
                         task_pair.MISMATCH)

    def test_absent_side_is_error_not_a_verdict(self):
        self.assertEqual(task_pair.pair(None, "PASS", None, H1), "ERROR")
        self.assertEqual(task_pair.pair("PASS", None, H1, None), "ERROR")

    def test_mismatch_is_never_pass(self):
        for va in task_pair.VERDICTS:
            self.assertNotEqual(task_pair.pair(va, "PASS" if va != "PASS" else
                                               "FAIL", H1, H2), "PASS")


class RunId(unittest.TestCase):
    def test_run_id_is_16_lowercase_hex(self):
        for tid in sorted(bank.TASKS):
            for _t, name, src, _exp in [s for s in bank.solutions() if s[0] == tid]:
                self.assertRegex(task_pair.run_id(src), r"^[0-9a-f]{16}$")

    def test_two_dispatches_of_one_source_differ(self):
        """S2-11 item 4: three drops of one solution are three events."""
        src = bank.TASKS[1]["ref"]
        ids = {task_pair.run_id(src) for _ in range(3)}
        self.assertEqual(len(ids), 3)

    def test_one_dispatch_keeps_its_id(self):
        src = bank.TASKS[1]["ref"]
        a = task_pair.dispatch_id(src, nonce="1")
        b = task_pair.dispatch_id(src, nonce="1")
        self.assertEqual(a, b)

    def test_the_source_is_still_named_by_the_prefix(self):
        src = bank.TASKS[2]["ref"]
        head = hashlib.sha256(src.encode("utf-8")).hexdigest()[:8]
        self.assertTrue(task_pair.run_id(src).startswith(head))

    def test_282_rows_have_distinct_keys(self):
        rows = set()
        for tid in sorted(bank.TASKS):
            task = bank.task_dict(tid)
            for _t, name, src, _exp in [s for s in bank.solutions() if s[0] == tid]:
                rid = task_pair.run_id(src)
                for case in task["cases"]:
                    rows.add((tid, case["case_id"], rid))
        self.assertEqual(len(rows), 282)


class Frames(unittest.TestCase):
    def test_mtf_roundtrip_and_line_length(self):
        line = task_pair.build_mtf(10, 5, "RUN_MISMATCH", "PASS", "FAIL",
                                   task_pair.ABSENT, RUN)
        self.assertLessEqual(len(line), 240)
        row = task_pair.parse_mtf(line)
        self.assertEqual(row["final"], "RUN_MISMATCH")
        self.assertEqual(row["run"], RUN)

    def test_payload_is_the_frame_without_tag(self):
        line = task_pair.build_mtf(3, 2, "PASS", "PASS", "PASS", H1, RUN)
        self.assertEqual(task_pair.record_payload(line),
                         "3|2|PASS|PASS|PASS|%s|%s" % (H1, RUN))

    def test_mtx_and_mtf_cannot_be_confused(self):
        mtx = task_pair.build_mtx(1, 1, "PASS", "PASS", "PASS", H1, RUN)
        with self.assertRaises(ValueError):
            task_pair.parse_mtf(mtx)
        with self.assertRaises(ValueError):
            task_pair.parse_mtx(task_pair.build_mtf(1, 1, "PASS", "PASS",
                                                    "PASS", H1, RUN))

    def test_receipt_roundtrip(self):
        line = task_pair.build_receipt(1, 2, RUN, 12345)
        self.assertEqual(task_pair.parse_receipt(line)["seq"], 12345)
        miss = task_pair.build_receipt(1, 2, RUN, None)
        self.assertIsNone(task_pair.parse_receipt(miss)["seq"])

    def test_refusals(self):
        bad = [
            ("-", "-", "ERROR"),                      # nobody ran it
            ("-", "PASS", "PASS"),                    # absent but decided
            ("PASS", "PASS", "ERROR"),                # two answers hidden
            ("ERROR", "PASS", "ERROR"),               # one ERROR hiding a PASS
            ("PASS", "FAIL", "PASS"),                 # mismatch called PASS
            ("PASS", "PASS", "PASS"),                 # (control: must pass)
        ]
        for va, vb, final in bad[:-1]:
            self.assertTrue(task_pair.check_final(va, vb, final),
                            "%s/%s/%s should be refused" % (va, vb, final))
        self.assertEqual(task_pair.check_final(*bad[-1]), [])

    def test_two_errors_are_an_error(self):
        # S2-10: ERROR is a real verdict here (the task raised), not "someone
        # was missing".  Refusing it dropped 26 rows at the coordinator.
        self.assertEqual(task_pair.check_final("ERROR", "ERROR", "ERROR"), [])
        self.assertEqual(task_pair.pair("ERROR", "ERROR", "-", "-"), "ERROR")
        line = task_pair.build_mtf(4, 0, "ERROR", "ERROR", "ERROR",
                                   task_pair.ABSENT, RUN)
        self.assertLessEqual(len(line), 240)
        self.assertEqual(task_pair.parse_mtf(line)["final"], "ERROR")
        with self.assertRaises(ValueError):
            task_pair.build_mtf(1, 1, "PASS", "PASS", "PASS", "not-a-sha", RUN)
        with self.assertRaises(ValueError):
            task_pair.build_mtf(1, 1, "PASS", "PASS", "PASS", H1, "RUN")

    def test_every_verdict_pair_fits_the_line_limit(self):
        for va in task_pair.VERDICTS + (task_pair.ABSENT,):
            for vb in task_pair.VERDICTS + (task_pair.ABSENT,):
                final = task_pair.pair(None if va == "-" else va,
                                       None if vb == "-" else vb, H1, H1)
                if task_pair.check_final(va, vb, final):
                    continue        # that triple cannot exist (see test_refusals)
                line = task_pair.build_mtf(10, 6, final, va, vb, H1, RUN)
                self.assertLessEqual(len(line), 240)


class DedupTable(unittest.TestCase):
    P = "1|1|PASS|PASS|PASS|" + H1 + "|" + RUN

    def test_same_result_twice_is_one_record(self):
        d = task_pair.Dedup()
        self.assertIsNone(d.lookup(1, 1, RUN, self.P))
        d.put(1, 1, RUN, self.P, 7)
        self.assertEqual(d.lookup(1, 1, RUN, self.P), 7)

    def test_another_result_for_the_same_run_is_a_new_record(self):
        # S2-10: RUN_MISMATCH injection sends the same solution with another
        # final.  The chain has to be able to hold both facts.
        d = task_pair.Dedup()
        d.put(1, 1, RUN, self.P, 7)
        other = self.P.replace("PASS|PASS|PASS", "RUN_MISMATCH|PASS|FAIL")
        self.assertIsNone(d.lookup(1, 1, RUN, other))

    def test_another_solution_is_another_record(self):
        d = task_pair.Dedup()
        d.put(1, 1, RUN, self.P, 7)
        self.assertIsNone(d.lookup(1, 1, "fedcba9876543210", self.P))

    def test_ring_forgets_the_oldest(self):
        d = task_pair.Dedup(slots=2)
        d.put(1, 1, "0" * 16, self.P, 1)
        d.put(1, 2, "0" * 16, self.P, 2)
        d.put(1, 3, "0" * 16, self.P, 3)
        self.assertIsNone(d.lookup(1, 1, "0" * 16, self.P))
        self.assertEqual(d.lookup(1, 3, "0" * 16, self.P), 3)


if __name__ == "__main__":
    unittest.main()
