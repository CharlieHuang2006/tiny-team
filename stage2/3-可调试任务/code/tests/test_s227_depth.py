"""S2-27: one depth rule for both arms -- each value gets its own 4 levels.

The rule (intent.md, 子项目 3 第四轮): every *argument value* and `expect`
each have 4 container levels of their own (a scalar is 0; each list/tuple
around it is 1).  The `args` list itself is not a level: it only has to be a
list of at most 8 values.  Before S2-27 the three checks disagreed:

    task_check.check()             args list counted as a level -> params <= 3
    task_check.literal_payload_reasons()  counted from (args, expect)
                                   -> params <= 2, expect <= 3
    runner._ok(ARGS, 0)            args list counted as a level -> params <= 3
    board value_ok_safe(args)      args list counted as a level -> params <= 3

These tests pin the agreed rule on every voice that can be run without a
board: `task_check.check` (the JSON path), `task_check.literal_payload_reasons`
(the wire/injection path, payload = `repr((tuple(args), expect))`), and the
MicroPython model (`mpy_sandbox/runner.py`).  The fourth voice -- the board's
`value_ok_safe(args)` -- is in `S2-27-boundary.jsonl`.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import task_check  # noqa: E402
import task_model  # noqa: E402

DEEP4 = [[[[1, 2], [3]]]]          # 4 container levels
DEEP5 = [[[[[1, 2], [3]]]]]        # 5 container levels


def make_task(args, expect, task_id=1):
    """A task whose first def returns `expect`, so PASS means it ran."""
    src = "def f(*a):\n    return %r\n" % (expect,)
    return dict(task_id=task_id, entry="f", src=src,
                cases=[dict(case_id=0, args=args, expect=expect)])


def wire_text(args, expect):
    """The exact payload task_pack puts on the wire."""
    return repr((tuple(args), expect))


class TaskCheckPath(unittest.TestCase):
    """`task_check.check()` -- the JSON path (what a packer runs)."""

    def test_argument_with_four_levels_is_accepted(self):
        self.assertEqual(task_check.check(make_task([DEEP4], 0)), [])

    def test_argument_with_five_levels_is_rejected(self):
        why = task_check.check(make_task([DEEP5], 0))
        self.assertTrue(why, "a 5-level argument must be refused")
        self.assertTrue(any("args[0]" in r for r in why), why)

    def test_expect_keeps_its_four_levels(self):
        self.assertEqual(task_check.check(make_task([], DEEP4)), [])
        self.assertTrue(task_check.check(make_task([], DEEP5)))

    def test_the_args_list_is_not_counted_as_a_level(self):
        # one argument, four levels inside it: 1 + 4 must not become 5.
        self.assertEqual(task_check.check(make_task([DEEP4], DEEP4)), [])

    def test_deep_argument_at_the_eighth_position(self):
        args = [0, 0, 0, 0, 0, 0, 0, DEEP4]
        self.assertEqual(task_check.check(make_task(args, 0)), [])
        args[7] = DEEP5
        self.assertTrue(task_check.check(make_task(args, 0)))

    def test_args_item_limit_is_still_eight(self):
        self.assertEqual(task_check.check(make_task([0] * 8, 0)), [])
        why = task_check.check(make_task([0] * 9, 0))
        self.assertTrue(any("limit 8" in r for r in why), why)

    def test_a_path_names_the_argument_not_the_list(self):
        # the message has to point at the argument that is too deep.
        why = task_check.check(make_task([[DEEP5]], 0))
        self.assertTrue(any(r.startswith("cases[0].args[0][0]") for r in why),
                        why)


class WirePayloadPath(unittest.TestCase):
    """`literal_payload_reasons()` -- what the model and the board see."""

    def test_four_levels_on_both_arms_is_literal(self):
        self.assertEqual(
            task_check.literal_payload_reasons(wire_text([DEEP4], DEEP4)), [])

    def test_five_levels_in_an_argument_is_refused(self):
        self.assertTrue(task_check.literal_payload_reasons(
            wire_text([DEEP5], 0)))

    def test_five_levels_in_expect_is_refused(self):
        self.assertTrue(task_check.literal_payload_reasons(
            wire_text([], DEEP5)))

    def test_deep_argument_first_and_eighth(self):
        first = [DEEP4] + [0] * 7
        eighth = [0] * 7 + [DEEP4]
        for args in (first, eighth):
            self.assertEqual(
                task_check.literal_payload_reasons(wire_text(args, 0)), [],
                args)

    def test_payload_with_nine_arguments_is_refused(self):
        why = task_check.literal_payload_reasons(wire_text([0] * 9, 0))
        self.assertTrue(why, "nine arguments must be refused on the wire")

    def test_non_literals_are_still_refused(self):
        for text in ("(([__import__('os')],), 1)", "(([1.5],), 1)",
                     "(([1 + 1],), 2)"):
            self.assertTrue(task_check.literal_payload_reasons(text), text)


@unittest.skipUnless(task_model.available(), "the MicroPython model is not built")
class Model(unittest.TestCase):
    """The reference model runs runner.py, so this is the model's own rule."""

    def _verdict(self, args, expect):
        task = make_task(args, expect)
        return task_model.run_case(task["src"], "f", task["cases"][0]["args"],
                                   expect, 0)["verdict"]

    def test_four_level_argument_passes(self):
        self.assertEqual(self._verdict([DEEP4], DEEP4), "PASS")

    def test_five_level_argument_is_rejected(self):
        self.assertEqual(self._verdict([DEEP5], 0), "REJECTED")

    def test_five_level_expect_is_rejected(self):
        self.assertEqual(self._verdict([], DEEP5), "REJECTED")

    def test_nine_arguments_are_rejected(self):
        self.assertEqual(self._verdict([0] * 9, 0), "REJECTED")

    def test_wire_case_uses_the_same_payload_rule(self):
        src = "def f(*a):\n    return %r\n" % (DEEP4,)
        row = task_model.run_wire_case(src, wire_text([DEEP4], DEEP4))
        self.assertEqual(row["verdict"], "PASS", row)


if __name__ == "__main__":
    unittest.main()
