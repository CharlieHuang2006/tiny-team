import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import task_check  # noqa: E402
from bank import tasks as bank  # noqa: E402

ALLOWED = {"PASS", "FAIL", "ERROR", "TIMEOUT", "MEMORY", "REJECTED"}


class Structure(unittest.TestCase):
    def test_at_least_ten_tasks(self):
        self.assertGreaterEqual(len(bank.TASKS), 10)

    def test_five_cases_per_task(self):
        for tid, t in bank.TASKS.items():
            self.assertGreaterEqual(len(t["cases"]), 5, tid)

    def test_three_bugs_per_task(self):
        for tid, t in bank.TASKS.items():
            self.assertGreaterEqual(len(t["bugs"]), 3, tid)

    def test_case_ids_are_indices_and_unique(self):
        for tid in bank.TASKS:
            task = bank.task_dict(tid)
            ids = [c["case_id"] for c in task["cases"]]
            self.assertEqual(ids, list(range(len(ids))), tid)

    def test_expected_verdicts_are_known(self):
        for tid, t in bank.TASKS.items():
            for name, expect, _src, _note in t["bugs"]:
                self.assertIn(expect, ALLOWED, (tid, name))

    def test_every_task_has_a_reject_and_an_error(self):
        have_reject = 0
        have_error = 0
        for tid, t in bank.TASKS.items():
            names = {name: expect for name, expect, _s, _n in t["bugs"]}
            if "REJECTED" in names.values():
                have_reject += 1
            if "ERROR" in names.values():
                have_error += 1
        self.assertGreaterEqual(have_reject, 3)
        self.assertGreaterEqual(have_error, 3)

    def test_bank_covers_every_verdict(self):
        seen = set()
        for _tid, _name, _src, expect in bank.solutions():
            seen.add("PASS" if _name == "ref" else expect)
        for v in ("PASS", "FAIL", "ERROR", "TIMEOUT", "MEMORY", "REJECTED"):
            self.assertIn(v, seen)

    def test_bug_names_unique_per_task(self):
        for tid, t in bank.TASKS.items():
            names = [b[0] for b in t["bugs"]]
            self.assertEqual(len(names), len(set(names)), tid)

    def test_sources_stay_small(self):
        for _tid, _name, src, _expect in bank.solutions():
            self.assertLessEqual(len(src.encode("utf-8")), 1024)

    def test_every_documented_bug_says_why(self):
        for tid, t in bank.TASKS.items():
            for name, _expect, _src, note in t["bugs"]:
                self.assertTrue(bank.bug_notes(tid, name), (tid, name))
                self.assertGreaterEqual(len(note), 4)

    def test_reference_solutions_pass_checks(self):
        for tid in bank.TASKS:
            self.assertEqual(task_check.check(bank.task_dict(tid)), [], tid)


if __name__ == "__main__":
    unittest.main()
