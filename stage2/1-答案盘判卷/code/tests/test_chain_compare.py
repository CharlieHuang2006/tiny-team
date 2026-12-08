"""S2-11: `s207_chain.compare_with` -- the re-run must match S2-07 row by row.

`bb_seq` is excluded on purpose: the card keeps growing, so the same judgement
lands on a different seq in a later run.  A comparison that included it would
report a difference on every row of a correct re-run.
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import s207_chain as C          # noqa: E402


def row(task, case, sol, verdict, sha="aa", truth=None, seq=1):
    return dict(task=task, case=case, solution=sol, verdict=verdict,
                got_sha=sha, truth=truth if truth else verdict, bb_seq=seq)


def write(rows):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False)
    for r in rows:
        f.write(json.dumps(r) + "\n")
    f.close()
    return f.name


class CompareTest(unittest.TestCase):
    def test_identical_rows_match(self):
        rows = [row(1, 0, "ref", "PASS"), row(1, 0, "wrong0", "FAIL")]
        path = write(rows)
        try:
            r = C.compare_with(rows, path)
        finally:
            os.unlink(path)
        self.assertEqual((r["same"], r["different"], r["missing"]), (2, 0, 0))

    def test_new_seq_is_not_a_difference(self):
        now = [row(1, 0, "ref", "PASS", seq=900)]
        old = write([row(1, 0, "ref", "PASS", seq=12)])
        try:
            r = C.compare_with(now, old)
        finally:
            os.unlink(old)
        self.assertEqual(r["different"], 0)

    def test_changed_verdict_is_a_difference(self):
        now = [row(1, 0, "ref", "FAIL")]
        old = write([row(1, 0, "ref", "PASS")])
        try:
            r = C.compare_with(now, old)
        finally:
            os.unlink(old)
        self.assertEqual(r["different"], 1)
        self.assertIn("verdict", r["details"][0])

    def test_row_absent_from_the_old_run_is_reported(self):
        now = [row(4, 2, "ref", "PASS")]
        old = write([row(1, 0, "ref", "PASS")])
        try:
            r = C.compare_with(now, old)
        finally:
            os.unlink(old)
        self.assertEqual((r["missing"], r["same"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
