import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import s210_live  # noqa: E402
import task_pair   # noqa: E402


def row(final="PASS", **kw):
    base = dict(task_id=1, solution="ref", case_id=0, run="0123456789abcdef",
                expect_verdict="PASS", expect_sha=None, final=final,
                va=None, vb=None, got_sha=None, same_verdict=True,
                same_sha=True, bb_seq=1, unlogged=False, rtt_ms=100,
                receipt_ms=5)
    base.update(kw)
    return base


class Summary(unittest.TestCase):
    def test_counts_are_the_rows_own_facts(self):
        rows = [row(), row(), row(final="RUN_MISMATCH", same_verdict=False,
                                  same_sha=False),
                row(final="ERROR", va="PASS", vb="-", bb_seq=None,
                    unlogged=True, same_verdict=False, same_sha=False),
                row(final=None, same_verdict=False, same_sha=False,
                    bb_seq=None, unlogged=False)]
        s = s210_live.summarize(rows)
        self.assertEqual(s["rows"], 5)
        self.assertEqual(s["finals"]["PASS"], 2)
        self.assertEqual(s["finals"]["RUN_MISMATCH"], 1)
        self.assertEqual(s["finals"]["no_reply"], 1)
        self.assertEqual(s["mismatch"], 1)
        self.assertEqual(s["unlogged"], 1)
        self.assertEqual(s["bb_seq_missing"], 2)
        self.assertEqual(s["same_verdict"], 2)
        self.assertEqual(s["same_sha"], 2)
        self.assertEqual(s["rtt_ms_median"], 100)


class FakeLink(object):
    """Just enough of Link for the runner: canned read chunks, recorded writes."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.sent = []

    def send(self, line):
        self.sent.append(line)

    def read_lines(self, timeout=0.0):
        return self.chunks.pop(0) if self.chunks else []

    def drain(self, seconds):
        return []


class SameChunkReceipt(unittest.TestCase):
    """S2-10 regression: MTX and MTFR arrive in one read chunk.

    wait_mtx() used to `return` on MTX, dropping every line after it in that
    chunk -- the receipt was on the wire but the row said `unlogged` and the
    chain comparison would have blamed the board for a Mac-side bug.
    """

    RUN = "0123456789abcdef"

    def test_receipt_behind_the_result_in_one_chunk_survives(self):
        mtx = task_pair.build_mtx(1, 0, "PASS", "PASS", "PASS", "a" * 64,
                                  self.RUN)
        mtfr = task_pair.build_receipt(1, 0, self.RUN, 7)
        r = s210_live.Runner(FakeLink([[mtx, mtfr]]), {})
        row = r.wait_mtx(1, 0)
        self.assertEqual(row["final"], "PASS")
        rec = r.wait_receipt(1, 0, self.RUN, timeout=0.01)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["seq"], 7)


class BankCases(unittest.TestCase):
    def test_limit_is_respected_and_order_is_the_bank(self):
        out = s210_live._bank_cases(10)
        self.assertEqual(len(out), 10)
        self.assertEqual(out[0][0], 1)          # task 1 first
        self.assertEqual(out[0][1], "ref")
        self.assertEqual(out[1][3], 1)          # case index advances
        self.assertEqual(len(set((t, n, c) for t, n, _s, c in out)), 10)


class Modes(unittest.TestCase):
    def test_every_ticket_mode_has_an_entry(self):
        for mode in ("bank", "dropA", "dropB", "dedup", "dedupnew", "spoof", "mismatch",
                     "hang"):
            self.assertIn(mode, s210_live.MODES)

    def test_mismatch_recipe_uses_the_coordinator_switch(self):
        # MTM is a *reporting* switch: the task bytes must be untouched, so the
        # injection only ever changes one nibble of got_sha or one verdict.
        self.assertTrue(s210_live.HANG_SRC.startswith("def f(x):"))
        self.assertIn("MTM|A|", open(os.path.join(
            CODE, "s210_live.py"), encoding="utf-8").read())


if __name__ == "__main__":
    unittest.main()
