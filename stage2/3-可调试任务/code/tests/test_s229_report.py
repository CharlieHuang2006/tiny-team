"""S2-29: 321 tasks / 2228 cases, judged from the run's own rows.

S2-25's `s225_report` already answers the four mechanical questions the ticket
repeats (chain vs rows, the 52 controls, board vs model, required columns).
S2-29 adds one more: **dry and live, row by row** -- which rows changed verdict
once the boards ran them, and which rows exist on only one side.

That last distinction is the one that goes wrong quietly: a row that is in the
dry file and missing from the live file is *not* "unchanged" (L02 -- a missing
thing is not a value).  It is listed with `why` saying which side it is missing
from.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import s229_report    # noqa: E402


def row(task_id=28001, case_id=0, final="PASS", va="PASS", vb="PASS",
        got_sha="a" * 64, model_verdict="PASS", seq=100, set_name="S2-29"):
    return dict(set=set_name, task_id=task_id, case_id=case_id, expect=True,
                final=final, va=va, vb=vb, got_sha=got_sha,
                model_verdict=model_verdict, model_got_sha=got_sha,
                cpython_got_repr="True", run="r", seq=seq)


def check_rejected(task_id=28002, case_id=3):
    return row(task_id=task_id, case_id=case_id, final="REJECTED",
               va="REJECTED", vb="REJECTED", got_sha="-",
               model_verdict="REJECTED", seq=None)


class TestDryVsLive(unittest.TestCase):
    def test_identical_runs_are_all_matched_and_no_diffs(self):
        dry = [row(case_id=0), row(case_id=1, task_id=28005)]
        live = [row(case_id=1, task_id=28005), row(case_id=0)]
        got = s229_report.dry_vs_live(dry, live)
        self.assertEqual(got["diffs"], [])
        self.assertEqual(got["matched"], 2)
        self.assertEqual((got["dry_rows"], got["live_rows"]), (2, 2))

    def test_a_changed_final_is_listed_with_both_sides(self):
        dry = [row(task_id=25142, case_id=5, final="REJECTED",
                   va="REJECTED", vb="REJECTED", got_sha="-")]
        live = [row(task_id=25142, case_id=5, final="TIMEOUT",
                    va="TIMEOUT", vb="TIMEOUT", got_sha="-")]
        got = s229_report.dry_vs_live(dry, live)
        self.assertEqual(len(got["diffs"]), 1)
        d = got["diffs"][0]
        self.assertEqual((d["task_id"], d["case_id"]), (25142, 5))
        self.assertEqual((d["dry"], d["live"]), ("REJECTED", "TIMEOUT"))
        self.assertEqual(d["why"], "final differs")

    def test_a_row_missing_from_live_is_listed_not_called_same(self):
        """L02: absent from one side is a finding, not "unchanged"."""
        dry = [row(case_id=0), row(case_id=1)]
        live = [row(case_id=0)]
        got = s229_report.dry_vs_live(dry, live)
        self.assertEqual(len(got["diffs"]), 1)
        d = got["diffs"][0]
        self.assertEqual(d["case_id"], 1)
        self.assertEqual(d["live"], None)
        self.assertEqual(d["dry"], "PASS")
        self.assertEqual(d["why"], "only in dry")
        self.assertEqual(got["matched"], 1)

    def test_a_row_missing_from_dry_is_listed_too(self):
        got = s229_report.dry_vs_live([row(case_id=0)],
                                      [row(case_id=0), row(case_id=9)])
        d = got["diffs"][0]
        self.assertEqual((d["case_id"], d["dry"], d["live"]), (9, None, "PASS"))
        self.assertEqual(d["why"], "only in live")

    def test_key_is_task_and_case_and_set_not_position(self):
        dry = [row(case_id=0, task_id=28001, final="PASS"),
               row(case_id=0, task_id=28002, final="FAIL")]
        live = [row(case_id=0, task_id=28002, final="PASS"),
                row(case_id=0, task_id=28001, final="PASS")]
        got = s229_report.dry_vs_live(dry, live)
        self.assertEqual([(d["task_id"], d["case_id"]) for d in got["diffs"]],
                         [(28002, 0)])

    def test_a_task_repeated_in_one_file_is_reported(self):
        dry = [row(case_id=0), row(case_id=0)]
        got = s229_report.dry_vs_live(dry, [row(case_id=0)])
        self.assertEqual(got["duplicate_keys"], [("S2-29", 28001, 0)])


class TestBuildReport(unittest.TestCase):
    def test_sizes_columns_and_chain_come_from_the_live_rows(self):
        live = [row(case_id=0, seq=10), check_rejected(case_id=1)]
        res = s229_report.build_report([row(case_id=0), check_rejected(case_id=1)],
                                       live, expect_rows=2)
        self.assertEqual(res["rows"], 2)
        self.assertEqual(res["tasks"], 2)
        self.assertEqual(res["chain"]["seq_rows"], 1)
        self.assertEqual(res["chain"]["check_rejected"], 1)
        self.assertEqual(res["chain"]["unlogged"], 0)
        self.assertEqual(res["missing_fields"], [])
        self.assertEqual(res["finals"], {"PASS": 1, "REJECTED": 1})

    def test_controls_are_the_52_reference_tasks_only(self):
        live = [row(task_id=29001, case_id=0), row(task_id=28001, case_id=0),
                row(task_id=29052, case_id=0, final="FAIL")]
        res = s229_report.build_report(live, live, expect_rows=3)
        ctrl = res["control"]
        self.assertEqual(ctrl["tasks"], 2)
        self.assertEqual([bad["task_id"] for bad in ctrl["not_pass"]], [29052])

    def test_ok_needs_the_right_row_count_and_columns_and_clean_chain(self):
        live = [row(case_id=0, seq=10), row(case_id=1, seq=11)]
        good = s229_report.build_report(live, live, expect_rows=2)
        self.assertTrue(good["ok"])
        short = s229_report.build_report(live, live, expect_rows=3)
        self.assertFalse(short["ok"])
        self.assertFalse(short["structural"]["rows_ok"])
        unlogged = [row(case_id=0, seq=None, final="PASS")]
        bad = s229_report.build_report(unlogged, unlogged, expect_rows=1)
        self.assertFalse(bad["structural"]["unlogged"])
        self.assertFalse(bad["ok"])

    def test_dry_vs_live_travels_with_the_report(self):
        dry = [row(case_id=0, final="PASS")]
        live = [row(case_id=0, final="FAIL", va="FAIL", vb="FAIL")]
        res = s229_report.build_report(dry, live, expect_rows=1)
        self.assertEqual(res["dry_vs_live"]["diffs"][0]["why"], "final differs")
        self.assertEqual(res["board_vs_model"]["disagree"][0]["case_id"], 0)


if __name__ == "__main__":
    unittest.main()

