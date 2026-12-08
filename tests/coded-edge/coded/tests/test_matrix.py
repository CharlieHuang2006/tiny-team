"""Matrix decision policy: the numbers in the T-04 table depend on these rules."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import codec
import matrix
import simlink
import tasks


def encoded(enc, seed=1, rows=2):
    n, k = matrix.N_K[enc]
    gen = codec.generator(enc, n, k)
    task = tasks.make_mv(seed, 4, k, rows)
    shards = codec.encode_rows(task["blocks"], gen)
    vals = [codec.dot_rows(shard, task["x"]) for shard in shards]
    return gen, k, rows, task, vals


class TestPolicy(unittest.TestCase):
    def test_exactly_k_decodes_under_accept_k(self):
        gen, k, rows, task, vals = encoded("parity")
        d = matrix.decide(gen, {0: vals[0], 1: vals[1]}, k, rows, policy="accept_k")
        self.assertEqual(d["outcome"], "decoded")
        self.assertTrue(tasks.check_mv(d["blocks"], task)["ok"])

    def test_exactly_k_is_refused_under_strict(self):
        gen, k, rows, task, vals = encoded("parity")
        d = matrix.decide(gen, {0: vals[0], 1: vals[1]}, k, rows, policy="strict")
        self.assertEqual(d["outcome"], "refused_unverified")
        self.assertIsNone(d["blocks"])

    def test_fewer_than_k_is_refused_under_both_policies(self):
        gen, k, rows, task, vals = encoded("vandermonde")
        for policy in ("accept_k", "strict"):
            d = matrix.decide(gen, {0: vals[0]}, k, rows, policy)
            self.assertEqual(d["outcome"], "refused_short")
            self.assertIsNone(d["blocks"])

    def test_a_self_consistent_lie_at_exactly_k_is_undetectable(self):
        """The F6 window: with nothing left over, MDS cannot tell - say it with a
        number, which is why the table reports these as false accepts."""
        gen, k, rows, task, vals = encoded("parity")
        lie = list(vals[1])
        lie[0] = (lie[0] + 1) % tasks.P
        d = matrix.decide(gen, {0: vals[0], 1: lie}, k, rows, policy="accept_k")
        self.assertEqual(d["outcome"], "decoded")
        self.assertFalse(tasks.check_mv(d["blocks"], task)["ok"])

    def test_parity_refuses_three_disagreeing_shards(self):
        gen, k, rows, task, vals = encoded("parity")
        lie = list(vals[1])
        lie[0] = (lie[0] + 1) % tasks.P
        d = matrix.decide(gen, {0: vals[0], 1: lie, 2: vals[2]}, k, rows)
        self.assertEqual(d["outcome"], "refused_inconsistent")
        self.assertIsNone(d["blocks"])

    def test_vandermonde_names_the_one_liar(self):
        gen, k, rows, task, vals = encoded("vandermonde")
        lie = list(vals[1])
        lie[-1] = (lie[-1] + 7) % tasks.P
        d = matrix.decide(gen, {0: vals[0], 1: lie, 2: vals[2], 3: vals[3]}, k, rows)
        self.assertEqual(d["outcome"], "decoded")
        self.assertEqual(d["blamed"], 1)
        self.assertTrue(tasks.check_mv(d["blocks"], task)["ok"])


class TestGrading(unittest.TestCase):
    def test_false_accept_never_grades_ok(self):
        row = {"scenario": "F6", "expect": "decoded", "false_accept": True,
               "decoded_ok": True, "outcome": "decoded", "blamed": None}
        self.assertFalse(matrix.grade(row))

    def test_f6_wants_localisation_on_the_mds_code(self):
        base = {"scenario": "F6", "expect": "locate", "false_accept": False,
                "decoded_ok": True, "outcome": "decoded"}
        self.assertTrue(matrix.grade(dict(base, blamed=1)))
        self.assertFalse(matrix.grade(dict(base, blamed=None)))

    def test_f6_wants_a_refusal_on_parity(self):
        base = {"scenario": "F6", "expect": "refuse", "false_accept": False,
                "decoded_ok": False, "blamed": None}
        self.assertTrue(matrix.grade(dict(base, outcome="refused_inconsistent")))
        self.assertFalse(matrix.grade(dict(base, outcome="decoded")))


class TestStrictIsTheDefault(unittest.TestCase):
    """T-12 B: Gary's ruling is the shipped default, not an opt-in flag."""

    def test_decide_defaults_to_strict(self):
        gen, k, rows, task, vals = encoded("parity")
        d = matrix.decide(gen, {0: vals[0], 1: vals[1]}, k, rows)
        self.assertEqual(d["outcome"], "refused_unverified")
        self.assertIsNone(d["blocks"])

    def test_run_mv_records_the_default_policy(self):
        clock = simlink.Clock()
        row = matrix.run_mv(simlink.IDEAL, "parity", "F1", 0, 1, clock, 4)
        self.assertEqual(row["policy"], "strict")

    def test_cli_default_is_strict_and_writes_v2_names_only_when_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = matrix.main(["--runs", "1", "--only", "F1", "--out-dir", tmp,
                                "--quiet", "--suffix=-v2"])
            with open(os.path.join(tmp, "T-04-summary-strict-v2.json"), encoding="utf-8") as fh:
                summary = json.load(fh)
        self.assertEqual(code, 0)
        self.assertEqual(summary["policy"], "strict")
        self.assertEqual(summary["runs_per_cell"], 1)
        self.assertTrue(all(c["policy"] == "strict" for c in summary["cells"]))


if __name__ == "__main__":
    unittest.main()
