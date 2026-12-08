"""The bank, end to end: reference solutions pass, known-wrong ones do not
sneak through, and the labels agree with an independently computed truth.

False PASS is the first metric: a judging board that lets a wrong program
through is worse than no board at all.
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import ans_pack            # noqa: E402
import judge_client        # noqa: E402
import judge_model as J    # noqa: E402
from bank import tasks     # noqa: E402


class Bank(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.lib, cls.rows = ans_pack.build(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_ten_tasks_five_cases_each(self):
        counts = {}
        for r in self.rows:
            counts[r["task"]] = counts.get(r["task"], 0) + 1
        self.assertEqual(len(counts), 10)
        self.assertTrue(all(n >= 5 for n in counts.values()), counts)

    def test_every_task_has_two_wrong_solutions(self):
        for tid, t in tasks.CASES.items():
            self.assertGreaterEqual(len(t["wrong"]), 2, tid)

    def test_verdicts_match_truth_and_no_false_pass(self):
        false_pass = 0
        checked = 0
        for tid in sorted(tasks.CASES):
            t = tasks.CASES[tid]
            for ci, case_in in enumerate(t["cases"]):
                expected = judge_client.run(tid, "ref", case_in.encode(), self.tmp.name)
                for sol in ["ref", "wrong0", "wrong1"]:
                    sub = judge_client.run(tid, sol, case_in.encode(), self.tmp.name)
                    v = J.judge(self.lib, tid, ci, sub)
                    truth = ("PASS" if
                             judge_client.truth_normalise(t["norm"], sub) ==
                             judge_client.truth_normalise(t["norm"], expected)
                             else "FAIL")
                    checked += 1
                    if v["verdict"] == "PASS" and truth == "FAIL":
                        false_pass += 1
                    self.assertEqual(v["verdict"], truth,
                                     "task %d case %d %s" % (tid, ci, sol))
        self.assertEqual(false_pass, 0)
        self.assertEqual(checked, 150)

    def test_reference_solution_passes_every_case(self):
        for tid in sorted(tasks.CASES):
            t = tasks.CASES[tid]
            for ci, case_in in enumerate(t["cases"]):
                sub = judge_client.run(tid, "ref", case_in.encode(), self.tmp.name)
                self.assertEqual(J.judge(self.lib, tid, ci, sub)["verdict"], "PASS",
                                 "task %d case %d" % (tid, ci))

    def test_unknown_task_is_unknown(self):
        self.assertEqual(J.judge(self.lib, 999, 0, b"anything")["verdict"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
