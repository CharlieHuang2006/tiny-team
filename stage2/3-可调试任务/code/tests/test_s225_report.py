"""S2-25: the 374-task run, judged from its own rows -- no board needed.

The ticket asks four mechanical questions, and every one of them is a fact
about the jsonl, not a verdict about a solution:

  * is the chain the same size as the rows, are the seq unique, is anything
    unlogged?  (a row the board answered without a record is the failure mode
    S2-10 found)
  * do the 52 control tasks (29001-29052, the reference implementations) all
    PASS?
  * where does the board disagree with the model, row by row?
  * does every row carry final/va/vb/got_sha/model_verdict?

The distinction that keeps this honest: a task refused by `task_check` never
reaches the board, so its rows have `seq: null`.  That is *not* "unlogged" --
calling it unlogged would blame the transport for a packing decision, and
counting it as a chain row would make the chain look shorter than the run.
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import s225_report    # noqa: E402


def row(task_id=25001, case_id=0, final="PASS", va="PASS", vb="PASS",
        got_sha="a" * 64, model_verdict="PASS", model_got_sha=None, seq=1,
        expect=True):
    return dict(set="S2-25", task_id=task_id, case_id=case_id,
                expect=expect, final=final, va=va, vb=vb, got_sha=got_sha,
                model_verdict=model_verdict,
                model_got_sha=model_got_sha or got_sha,
                cpython_got_repr="True", run="r", seq=seq)


def check_rejected(task_id=25300, case_id=0):
    return row(task_id=task_id, case_id=case_id, final="REJECTED",
               va="REJECTED", vb="REJECTED", got_sha=s225_report.ABSENT,
               model_verdict="REJECTED", model_got_sha=s225_report.ABSENT,
               seq=None)


class TestChainStats(unittest.TestCase):
    def test_contiguous_chain_is_clean(self):
        st = s225_report.chain_stats([row(seq=7), row(seq=8), row(seq=9)])
        self.assertEqual(st["board_rows"], 3)
        self.assertEqual(st["seq_rows"], 3)
        self.assertTrue(st["contiguous"])
        self.assertEqual(st["unlogged"], 0)
        self.assertEqual(st["duplicates"], [])
        self.assertEqual(st["gaps"], [])
        self.assertEqual((st["first"], st["last"]), (7, 9))

    def test_check_rejected_rows_are_not_unlogged_and_not_chain_rows(self):
        """A packing refusal never touched the board: seq null by design."""
        st = s225_report.chain_stats([row(seq=1), check_rejected(case_id=0),
                                      check_rejected(case_id=1)])
        self.assertEqual(st["rows"], 3)
        self.assertEqual(st["check_rejected"], 2)
        self.assertEqual(st["board_rows"], 1)
        self.assertEqual(st["seq_rows"], 1)
        self.assertEqual(st["unlogged"], 0)

    def test_a_board_row_without_a_seq_is_unlogged(self):
        lost = row(seq=None)
        st = s225_report.chain_stats([row(seq=1), lost])
        self.assertEqual(st["unlogged"], 1)
        self.assertEqual(st["unlogged_rows"],
                         [dict(task_id=25001, case_id=0, final="PASS")])

    def test_duplicate_seq_is_named(self):
        st = s225_report.chain_stats([row(seq=1), row(seq=1), row(seq=2)])
        self.assertEqual(st["duplicates"], [1])
        self.assertEqual(st["unique"], 2)

    def test_gap_is_named(self):
        st = s225_report.chain_stats([row(seq=1), row(seq=2), row(seq=4)])
        self.assertFalse(st["contiguous"])
        self.assertEqual(st["gaps"], [3])


class TestControlCheck(unittest.TestCase):
    def test_all_pass_controls(self):
        rows = [row(task_id=29001, case_id=0, seq=1),
                row(task_id=29052, case_id=5, seq=2)]
        res = s225_report.control_check(rows)
        self.assertEqual((res["tasks"], res["rows"]), (2, 2))
        self.assertEqual(res["not_pass"], [])

    def test_last_control_task_is_inside_the_range(self):
        """29052 is a control; 29053 is not.  Off-by-one here would hide it."""
        rows = [row(task_id=29052, case_id=0, final="FAIL", va="FAIL",
                    vb="FAIL", seq=1)]
        res = s225_report.control_check(rows)
        self.assertEqual(len(res["not_pass"]), 1)
        self.assertEqual(res["not_pass"][0]["task_id"], 29052)

    def test_candidate_failures_are_not_control_failures(self):
        rows = [row(task_id=29001, seq=1),
                row(task_id=25001, final="FAIL", va="FAIL", vb="FAIL", seq=2)]
        res = s225_report.control_check(rows)
        self.assertEqual(res["not_pass"], [])
        self.assertEqual(res["rows"], 1)


class TestBoardVsModel(unittest.TestCase):
    def test_agreement_and_disagreement_are_counted_per_row(self):
        rows = [row(task_id=25001, case_id=0, final="FAIL", va="FAIL",
                    vb="FAIL", model_verdict="PASS", seq=1),
                row(task_id=25002, case_id=0, final="PASS", seq=2)]
        res = s225_report.board_vs_model(rows)
        self.assertEqual((res["compared"], res["agree"]), (2, 1))
        self.assertEqual(len(res["disagree"]), 1)
        self.assertEqual(res["disagree"][0],
                         dict(task_id=25001, case_id=0, final="FAIL",
                              model_verdict="PASS", va="FAIL", vb="FAIL"))

    def test_sha_disagreement_is_its_own_question(self):
        """Same verdict, different bytes is still a disagreement about output."""
        rows = [row(task_id=25001, final="PASS", got_sha="a" * 64,
                    model_got_sha="b" * 64, seq=1)]
        res = s225_report.board_vs_model(rows)
        self.assertEqual(res["agree"], 1)
        self.assertEqual(res["sha_compared"], 1)
        self.assertEqual(res["sha_agree"], 0)
        self.assertEqual(res["sha_disagree"][0]["task_id"], 25001)

    def test_check_rejected_rows_are_not_compared(self):
        rows = [check_rejected()]
        res = s225_report.board_vs_model(rows)
        self.assertEqual(res["compared"], 0)

    def test_per_row_covers_every_row(self):
        rows = [row(seq=1), check_rejected(), row(task_id=25002, seq=2)]
        res = s225_report.board_vs_model(rows)
        self.assertEqual(len(res["per_row"]), 3)


class TestMissingFields(unittest.TestCase):
    def test_every_required_column_must_be_present(self):
        bad = row(seq=1)
        del bad["got_sha"]
        res = s225_report.missing_fields([row(seq=1), bad])
        self.assertEqual(res, [dict(task_id=25001, case_id=0,
                                    missing=["got_sha"])])

    def test_null_final_is_a_value_not_a_missing_column(self):
        """A board that never answered still has the column, with None in it."""
        res = s225_report.missing_fields([row(final=None, va=None, vb=None,
                                             seq=None)])
        self.assertEqual(res, [])


class TestBoardVsModelCsv(unittest.TestCase):
    """The ticket asks for the comparison row by row; a csv is a row by row."""

    def test_header_and_one_line_per_row(self):
        rows = [row(task_id=25001, case_id=0, seq=1), check_rejected()]
        lines = s225_report.board_vs_model_csv(rows)
        self.assertEqual(lines[0],
                         "task_id,case_id,final,model_verdict,sent,same")
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[1], "25001,0,PASS,PASS,true,true")
        self.assertEqual(lines[2], "25300,0,REJECTED,REJECTED,false,")


class TestLoadJsonl(unittest.TestCase):
    def test_blank_lines_are_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write(json.dumps(row(seq=1)) + "\n\n")
                f.write(json.dumps(row(seq=2)) + "\n")
            self.assertEqual(len(s225_report.load_jsonl(path)), 2)


if __name__ == "__main__":
    unittest.main()
