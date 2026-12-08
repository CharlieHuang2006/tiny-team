"""S2-20: the boundary set for the payload parse-tree limit, and the arithmetic.

The ticket (S2-20) says the value-depth rule (`value_ok` / `task_check` /
`runner._ok`, all `<= 4`) must be the only gate on value shape, and that the
parse-tree limit is a stack guard whose value is the tree depth of the deepest
payload the contract allows -- "not an arbitrary 64".

So this file checks three things:

  * the arithmetic: `mp_depth <= 2 * value_depth + 1`, expect may be 4 deep
    (9), the args tuple is itself a container so args may be 9, payload
    `1 + max` = 10, and S2-14's calibration pins board count = payload + 1,
    hence the new `S2_TREE_DEPTH` is 11;
  * the case set's own consistency: every case's declared verdict follows the
    value rules, every PASS case is under the new tree limit, both gates are
    actually exercised, and every payload fits the 240 B wire;
  * (when the model binary exists) `task_check` and the model agree with each
    case's declaration -- the third voice is the board, in
    `S2-20-boundary.jsonl`.

No board, no serial port in this file.
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
DATA = os.path.join(CODE, "..", "实操测试数据")
sys.path.insert(0, CODE)

import s216_depth        # noqa: E402
import s220_boundary as B  # noqa: E402
import task_check        # noqa: E402
import task_model        # noqa: E402


class ValueDepth(unittest.TestCase):

    def test_scalars_are_zero(self):
        for v in (0, -3, "abc", True, None):
            self.assertEqual(B.value_depth(v), 0, v)

    def test_one_bracket_is_one_level(self):
        self.assertEqual(B.value_depth([]), 1)
        self.assertEqual(B.value_depth([1]), 1)

    def test_only_brackets_count(self):
        self.assertEqual(B.value_depth([[[1, 2], [3]]]), 3)
        self.assertEqual(B.value_depth((((1,),),)), 3)

    def test_the_args_list_is_not_counted_as_a_level(self):
        # S2-27: `args` is a list of values, not one of their levels; each
        # argument and `expect` get 4 levels of their own.
        deep4 = [[[[1, 2], [3]]]]
        deep5 = [[[[[1, 2], [3]]]]]
        self.assertEqual(B.value_depth([deep4]), 5)   # the list adds one...
        self.assertEqual(B.value_depth(deep4), 4)
        self.assertTrue(B.legal([deep4], 0))
        self.assertTrue(B.legal([deep4], deep4))
        self.assertFalse(B.legal([deep5], 0))
        self.assertFalse(B.legal([0] * 9, 0))


class Arithmetic(unittest.TestCase):
    """`mp_depth <= 2 * value_depth + 1`, and the bound is reached."""

    def _shapes(self, depth):
        out = [0]
        if depth > 0:
            inner = self._shapes(depth - 1)
            for kind in (list, tuple):
                out.append(kind())
                out.extend(kind([x]) for x in inner[:4])
                out.extend(kind([x, x]) for x in inner[:4])
        seen, uniq = set(), []
        for v in out:
            key = repr(v)
            if key not in seen:
                seen.add(key)
                uniq.append(v)
        return uniq

    def test_bound_holds_on_shapes_up_to_four(self):
        for v in self._shapes(4):
            self.assertLessEqual(s216_depth.mp_depth(v),
                                 B.bound_of_value_depth(B.value_depth(v)), v)

    def test_two_item_chain_reaches_the_bound(self):
        v = 0
        for d in range(1, 5):
            v = [v, v]
            self.assertEqual(B.value_depth(v), d)
            self.assertEqual(s216_depth.mp_depth(v),
                             B.bound_of_value_depth(d), v)

    def test_deepest_legal_payload_is_twelve(self):
        self.assertEqual(B.CONTRACT_VALUE_DEPTH, 4)
        self.assertEqual(task_check.MAX_DEPTH, 4)
        self.assertEqual(B.MAX_ARGS, 8)
        self.assertEqual(task_check.MAX_ARGS, 8)
        self.assertEqual(B.max_legal_payload_depth(), 12)
        # and the bound is actually reached by a *legal* payload, both arms:
        expect_side = [[[[0, 0], [0, 0]], [0, 0]], 0]
        args_side = [[[[0, 0], [0, 0]], [[0, 0], [0, 0]]],
                     [[[0, 0], [0, 0]], [[0, 0], [0, 0]]]]
        self.assertTrue(B.legal([], expect_side))
        self.assertTrue(B.legal([args_side], 0))
        self.assertEqual(B.payload_depth([args_side], 0), 12)
        self.assertEqual(B.payload_depth([], expect_side), 10)

    def test_new_limit_is_thirteen(self):
        # S2-27: measured over every canonical legal shape (--legal sweep).
        self.assertEqual(B.new_tree_limit(), 13)
        self.assertEqual(B.DEEPEST_MEASURED, 13)
        # a payload exactly at the limit is legal; one past it is refused:
        deepest = [[[[0, 0], [0, 0]], [[0, 0], [0, 0]]],
                   [[[0, 0], [0, 0]], [[0, 0], [0, 0]]]]
        self.assertEqual(B.payload_depth([deepest], 0), 12)
        self.assertFalse(B.will_reject([deepest], 0))
        # the model says 12 on that payload, the real tree 13 (one node more,
        # table lookup vs testlist_star_expr), so the limit is the measurement,
        # not the formula: model 12 is *under* it, model 14 is past it.
        self.assertFalse(B.will_reject([], B._nest(0, 10)))   # model 12
        self.assertTrue(B.will_reject([], B._nest(0, 12)))    # model 14


@unittest.skipUnless(os.path.exists("/tmp/s209_tree2"),
                     "the v1.29.0 parse-tree harness is not here")
class MeasuredDepth(unittest.TestCase):
    """The real parse tree, not the model: measured with S2-09's harness."""

    def setUp(self):
        import s220_tree_depth
        self.T = s220_tree_depth

    def test_the_deepest_legal_payload_measures_thirteen(self):
        depth, _ = self.T.tree_depth(B.DEEPEST_MEASURED_PAYLOAD)
        self.assertEqual(depth, B.DEEPEST_MEASURED)
        self.assertEqual(depth, B.new_tree_limit())

    def test_every_pass_case_is_at_or_under_the_limit(self):
        over = []
        for case in B.CASES:
            if case["want"] != "PASS":
                continue
            probe = self.T.payload_text(case["args"], case["expect"])
            depth, _ = self.T.tree_depth(probe)
            if depth > B.new_tree_limit():
                over.append((case["label"], depth, probe))
        self.assertEqual(over, [])

    def test_empty_container_and_model_gap_are_real(self):
        # [[[[], 1], 2], 3]: model 8, real tree 9 (S2-20 wrote 10 here; the
        # rebuilt harness says 9 on the same payload and 11 on the S2-20
        # calibration payload, so the +1 ruler is unchanged and the 10 was an
        # over-count.  Recorded in the S2-27 report rather than smoothed over.)
        args, expect = [], [[[[], 1], 2], 3]
        depth, _ = self.T.tree_depth(self.T.payload_text(args, expect))
        self.assertEqual(B.payload_depth(args, expect), 8)
        self.assertEqual(depth, 9)
        # a fully constant payload folds into one node, at the root
        folded, _ = self.T.tree_depth(self.T.payload_text([], (((1,),),)))
        self.assertEqual(folded, 0)


class CaseSet(unittest.TestCase):
    """The set must follow the contract and actually exercise both gates."""

    def test_every_declared_verdict_follows_the_value_rules(self):
        for c in B.CASES:
            want = "PASS" if B.legal(c["args"], c["expect"]) else "REJECTED"
            self.assertEqual(c["want"], want, c["label"])

    def test_pass_cases_are_under_the_new_tree_limit(self):
        bad = [c["label"] for c in B.CASES
               if c["want"] == "PASS" and B.will_reject(c["args"], c["expect"])]
        self.assertEqual(bad, [])

    def test_both_gates_are_exercised(self):
        rejected = [c for c in B.CASES if c["want"] == "REJECTED"]
        by_value = [c["label"] for c in rejected
                    if not B.will_reject(c["args"], c["expect"])]
        by_tree = [c["label"] for c in rejected
                   if B.will_reject(c["args"], c["expect"])]
        # depth 5 in a narrow chain is still under the tree limit: value_ok
        # must be the one refusing it (that is what the ticket asks for).
        self.assertIn("d5-narrow-expect", by_value)
        self.assertIn("d5-narrow-args", by_value)
        # S2-27: nine arguments are refused by the args arm's item limit, not
        # by a depth rule, and the 5-deep wide chains are past the tree limit.
        self.assertIn("args9", by_value)
        self.assertIn("param-d5-first", by_tree)
        self.assertIn("d60-narrow", by_tree)

    def test_payloads_fit_the_wire(self):
        for c in B.CASES:
            self.assertLessEqual(c["payload_bytes"], B.PAYLOAD_MAX_BYTES,
                                 c["label"])

    def test_the_ticket_list_is_covered(self):
        labels = {c["label"] for c in B.CASES}
        for lab in ("d0-scalar", "d1-list", "d2-list", "d3-list", "d4-list",
                    "d4-widest", "d4-empty-last", "single-elem-tuple",
                    "d4-tuple-chain", "items64-expect", "items64-arg",
                    "param-d4-first", "param-d4-eighth", "param-d5-first",
                    "d5-narrow-expect"):
            self.assertIn(lab, labels)
        # both arms cover every depth 0..4
        for d in range(0, 5):
            self.assertIn(d, {c["value_depth"] for c in B.CASES
                              if c["want"] == "PASS"})
            self.assertIn(d, {c["arg_value_depth"] for c in B.CASES
                              if c["want"] == "PASS"})
        self.assertIn(5, {c["value_depth"] for c in B.CASES
                          if c["want"] == "REJECTED"})
        self.assertIn(5, {c["arg_value_depth"] for c in B.CASES
                          if c["want"] == "REJECTED"})


@unittest.skipUnless(os.path.isdir(os.path.join(DATA, "S2-12", "v2")),
                     "the S2-14 task sets are not here")
class S2_14History(unittest.TestCase):
    """What the new limit predicts for the 528 rows S2-14 ran."""

    def _cases(self):
        out = {}
        import s214_run
        for name in ("S2-12", "S2-17", "S2-19"):
            path = os.path.join(DATA, name, "v2")
            tasks, problems = s214_run.load_set(path)
            self.assertEqual(problems, [])
            for task in tasks:
                for case in task["cases"]:
                    out[(name, task["task_id"], case["case_id"])] = case
        return out

    def test_the_48_refusals_are_now_under_the_limit(self):
        cases = self._cases()
        rows = []
        with open(os.path.join(DATA, "S2-14-live.jsonl"), encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rows.append(json.loads(line))
        self.assertEqual(len(rows), 528)
        refused = []
        depths = []
        for row in rows:
            case = cases[(row["set"], row["task_id"], row["case_id"])]
            depth = B.payload_depth(case["args"], case["expect"])
            depths.append(depth)
            # the model said PASS on all 528, so all 528 are value-legal:
            self.assertTrue(B.legal(case["args"], case["expect"]),
                            (row["set"], row["task_id"], row["case_id"]))
            if row["final"] == "REJECTED":
                refused.append(depth)
            # the old ruler still replays this row exactly:
            self.assertEqual(depth >= 8, row["final"] == "REJECTED",
                             (row["set"], row["task_id"], row["case_id"]))
        self.assertEqual(len(refused), 48)
        self.assertLessEqual(max(depths), 10)      # never past the legal maximum
        self.assertEqual(min(refused), 8)
        self.assertEqual(max(refused), 10)         # S2-14 refused 8, 9 and 10
        # the new limit accepts every one of them:
        self.assertEqual([d for d in depths if d >= B.new_tree_limit()], [])


@unittest.skipUnless(task_model.available(), "the MicroPython model is not built")
class ModelView(unittest.TestCase):
    """task_check and the model must say what each case declares."""

    def test_host_rows_agree(self):
        rows = B.host_rows()
        bad = [(r["label"], r["task_check"], r["model_verdict"], r["want"])
               for r in rows if not B.agree(r, "model_verdict")]
        self.assertEqual(bad, [])

    def test_depth_five_is_refused_by_the_model(self):
        row = [r for r in B.CASES if r["label"] == "d5-narrow-expect"][0]
        task = B.make_task(row, 9999)
        got = s214_run_model_row(task)
        self.assertEqual(got, "REJECTED")


def s214_run_model_row(task):
    import s214_run
    return s214_run.model_view(task, task["cases"][0])["model_verdict"]


if __name__ == "__main__":
    unittest.main()
