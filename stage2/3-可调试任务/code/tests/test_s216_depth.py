"""S2-16: the board's payload parse-tree depth, as a ruler we can check.

S2-14 found that the board refuses 48 cases at `S3 tree check` (REJECTED, no
reason on the wire) while the model says PASS.  The cause is that `tree_ok()`
counts *parse-tree* nodes, not value depth: every `[`/`(` level costs one node
for the bracket and, when it holds two or more items, one more for the
`testlist_comp` the grammar puts around them.

S2-15 predicted "depth <= 6 passes" from the 528 board rows.  S2-16 is the
board test of that prediction, so the ruler has to be a model we can falsify:

  * the numbers below are counted by hand from `py/grammar.h`'s rules
    (`eval_input`, `atom_paren`, `atom_bracket`, `testlist_comp`),
  * `BoardCalibration` replays S2-14's 528 rows through the same rule and
    demands it agree with the board on every one of them,
  * `V3Prediction` says what the rule expects of the S2-15 v3 set.

No board, no model, no CPython: this file is arithmetic over the task files.
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
DATA = os.path.join(CODE, "..", "实操测试数据")
sys.path.insert(0, CODE)

import s216_depth     # noqa: E402


class MpDepth(unittest.TestCase):
    """One node per bracket, one more per `testlist_comp`, one for a scalar."""

    def test_scalars_are_one_node(self):
        for value in (0, -3, 2 ** 40, "abc", True, None):
            self.assertEqual(s216_depth.mp_depth(value), 1, value)

    def test_empty_containers_are_the_bracket_alone(self):
        # `()` and `[]` carry a NULL child: the bracket node, nothing else.
        self.assertEqual(s216_depth.mp_depth([]), 1)
        self.assertEqual(s216_depth.mp_depth(()), 1)

    def test_one_item_list_has_no_testlist_comp(self):
        self.assertEqual(s216_depth.mp_depth([7]), 2)

    def test_two_item_list_adds_testlist_comp(self):
        self.assertEqual(s216_depth.mp_depth([1, 2]), 3)

    def test_non_empty_tuple_adds_testlist_comp(self):
        self.assertEqual(s216_depth.mp_depth((1,)), 3)

    def test_nesting_adds_a_level_per_bracket(self):
        self.assertEqual(s216_depth.mp_depth([[1, 2]]), 4)
        self.assertEqual(s216_depth.mp_depth([[1, 2], [3]]), 5)
        self.assertEqual(s216_depth.mp_depth([[[1, 2], [3]]]), 6)


class PayloadDepth(unittest.TestCase):
    """The payload is `repr((tuple(args), expect))`: eval_input + the deeper arm."""

    def test_payload_counts_the_root(self):
        # `((1,), 2)`: eval_input -> tuple(args) -> testlist_comp -> 1
        self.assertEqual(s216_depth.payload_depth([1], 2), 4)

    def test_deeper_arm_wins(self):
        deep_args = s216_depth.payload_depth([[1, 2], [3]], 0)
        deep_expect = s216_depth.payload_depth([0], [[1, 2], [3]])
        self.assertEqual(deep_args, deep_expect)

    def test_case_depth_reads_args_and_expect(self):
        case = {"case_id": 0, "args": [[[1, 2]]], "expect": 3}
        self.assertEqual(s216_depth.case_depth(case), 7)

    def test_the_line_between_pass_and_reject(self):
        # S2-14 (firmware with S2_TREE_DEPTH 8): accepted depth 7, refused 8.
        self.assertEqual(s216_depth.payload_depth([[[1, 2]]], 3), 7)
        self.assertEqual(s216_depth.payload_depth([[[1, 2], [3]]], 0), 8)
        self.assertFalse(s216_depth.will_reject([[[1, 2]]], 3,
                                                s216_depth.OLD_LIMIT))
        self.assertTrue(s216_depth.will_reject([[[1, 2], [3]]], 0,
                                               s216_depth.OLD_LIMIT))

    def test_s2_20_limit_is_the_deepest_legal_payload_plus_one(self):
        # S2-20: the constant is the tree depth of the deepest legal payload
        # (10) plus the one-node offset S2-14 measured.
        self.assertEqual(s216_depth.OLD_LIMIT, 8)
        self.assertEqual(s216_depth.LIMIT, 11)
        deepest = [[[[0, 0], [0, 0]], [0, 0]], 0]
        self.assertEqual(s216_depth.payload_depth([], deepest), 10)
        self.assertFalse(s216_depth.will_reject([], deepest))
        at_eleven = [deepest]                    # one more bracket: payload 11
        self.assertEqual(s216_depth.payload_depth([], at_eleven), 11)
        self.assertTrue(s216_depth.will_reject([], at_eleven))

    def test_unpacked_args_are_a_tuple_on_the_wire(self):
        # task_pack.case_payload uses tuple(args); a one-element args list
        # must not look like a bare value.
        self.assertEqual(s216_depth.payload_depth([5], 6),
                         s216_depth.payload_depth((5,), 6))


def _tasks(version, sets=("S2-12", "S2-17", "S2-19")):
    """-> {(set, task_id): task} for the task files of one version."""
    out = {}
    for name in sets:
        directory = os.path.join(DATA, name, version)
        if not os.path.isdir(directory):
            continue
        for fname in sorted(os.listdir(directory)):
            if not fname.endswith(".json") or not fname[:-5].isdigit():
                continue
            with open(os.path.join(directory, fname), encoding="utf-8") as f:
                task = json.load(f)
            out[(name, task["task_id"])] = task
    return out


@unittest.skipUnless(os.path.exists(os.path.join(DATA, "S2-14-live.jsonl")),
                     "S2-14 board rows are not here")
class BoardCalibration(unittest.TestCase):
    """The rule must replay S2-14: 480 PASS <= 7, 48 REJECTED >= 8, no miss."""

    def test_s2_14_split_is_reproduced_exactly(self):
        tasks = _tasks("v2")
        rows = []
        with open(os.path.join(DATA, "S2-14-live.jsonl"), encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rows.append(json.loads(line))
        disagreements = []
        for row in rows:
            task = tasks[(row["set"], row["task_id"])]
            case = [c for c in task["cases"]
                    if c["case_id"] == row["case_id"]][0]
            predicted = s216_depth.will_reject(case["args"], case["expect"],
                                              s216_depth.OLD_LIMIT)
            if predicted != (row["final"] == "REJECTED"):
                disagreements.append((row["set"], row["task_id"],
                                      row["case_id"], row["final"],
                                      s216_depth.case_depth(case)))
        self.assertEqual(len(rows), 528)
        self.assertEqual(disagreements, [])


@unittest.skipUnless(os.path.isdir(os.path.join(DATA, "S2-19", "v3")),
                     "S2-15 v3 set is not here")
class V3Prediction(unittest.TestCase):
    """What the ruler expects from the set S2-16 puts on the board."""

    def test_v3_is_below_the_line(self):
        tasks = _tasks("v3")
        self.assertEqual(len(tasks), 16)
        cases = [c for t in tasks.values() for c in t["cases"]]
        self.assertEqual(len(cases), 107)
        over = [(t["task_id"], c["case_id"],
                 s216_depth.case_depth(c))
                for t in tasks.values() for c in t["cases"]
                if s216_depth.will_reject(c["args"], c["expect"])]
        self.assertEqual(over, [])


@unittest.skipUnless(os.path.exists(os.path.join(DATA, "S2-14-live.jsonl")),
                     "S2-14 board rows are not here")
class S2_20Prediction(unittest.TestCase):
    """With the new limit, S2-14's 528 rows must all be predicted accepted."""

    def test_no_row_is_predicted_refused(self):
        tasks = _tasks("v2")
        rows = []
        with open(os.path.join(DATA, "S2-14-live.jsonl"), encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rows.append(json.loads(line))
        over = []
        for row in rows:
            task = tasks[(row["set"], row["task_id"])]
            case = [c for c in task["cases"]
                    if c["case_id"] == row["case_id"]][0]
            if s216_depth.will_reject(case["args"], case["expect"]):
                over.append((row["set"], row["task_id"], row["case_id"],
                             s216_depth.case_depth(case)))
        self.assertEqual(over, [])
        # the 48 the old board refused are a subset of those rows, at 8..10,
        # so they are exactly what the S2-20 rerun has to turn green.
        refused = [r for r in rows if r["final"] == "REJECTED"]
        self.assertEqual(len(refused), 48)


if __name__ == "__main__":
    unittest.main()
