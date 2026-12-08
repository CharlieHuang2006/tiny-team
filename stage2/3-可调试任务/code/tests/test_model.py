import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import task_client  # noqa: E402
import task_model   # noqa: E402
from bank import tasks as bank  # noqa: E402

HAVE_MODEL = task_model.available()


def brief(tid, src, args, expect, wall=2.0):
    return task_model.run_case(src, bank.TASKS[tid]["entry"], args, expect,
                               0, wall)


@unittest.skipUnless(HAVE_MODEL, "MicroPython model not built")
class ReferenceSolutions(unittest.TestCase):
    def test_every_reference_case_passes(self):
        for tid in sorted(bank.TASKS):
            task = bank.task_dict(tid)
            for case in task["cases"]:
                row = task_model.run_case(task["src"], task["entry"],
                                          case["args"], case["expect"],
                                          case["case_id"])
                self.assertEqual(row["verdict"], "PASS",
                                 (tid, case["case_id"], row))

    def test_reference_matches_cpython_ground_truth(self):
        for tid in sorted(bank.TASKS):
            task = bank.task_dict(tid)
            for case in task["cases"]:
                ok, val = task_client.cp_truth(task["src"], task["entry"],
                                               case["args"])
                self.assertTrue(ok, (tid, case["case_id"], val))
                self.assertTrue(task_client.strict_eq(val, case["expect"]),
                                (tid, case["case_id"], val, case["expect"]))


@unittest.skipUnless(HAVE_MODEL, "MicroPython model not built")
class Verdicts(unittest.TestCase):
    def test_fail(self):
        t = bank.TASKS[1]
        row = brief(1, t["bugs"][0][2], [[1, 3]], 0)
        self.assertEqual(row["verdict"], "FAIL")
        self.assertEqual(row["got_repr"], "4")

    def test_error_with_line(self):
        t = bank.TASKS[1]
        row = brief(1, t["bugs"][3][2], [[]], 0)
        self.assertEqual(row["verdict"], "ERROR")
        self.assertEqual(row["exc_type"], "IndexError")
        self.assertIsNotNone(row["exc_line"])

    def test_timeout(self):
        t = bank.TASKS[5]
        row = brief(5, t["bugs"][0][2], ["abc"], "cba", wall=0.5)
        self.assertEqual(row["verdict"], "TIMEOUT")

    def test_over_limit_but_terminating_is_timeout(self):
        # 40M small-int steps (~1 s here)  take over 200 ms on this Mac but
        # finish well under the 2 s host backstop, so the verdict must come
        # from the 200 ms rule, not from the process being killed.  The result
        # is kept small on purpose (a big sum would be REJECTED by §1).
        src = ("def f():\n"
               "    x = 0\n"
               "    for i in range(40000000):\n"
               "        x = (x + 1) % 1000\n"
               "    return x\n")
        row = task_model.run_case(src, "f", [], 0, 0, 2.0)
        self.assertEqual(row["verdict"], "TIMEOUT")
        self.assertGreater(row["ms"], 200)

    def test_fixed_heap_is_256k(self):
        # ~400 KB of list is ~50k pointers+ints: larger than the 256 KiB
        # sandbox heap, smaller than 8 MiB.  Returning a scalar keeps the
        # result-size rule out of the way, so this is the heap-limit
        # mutation's red test.
        row = task_model.run_case(
            "def f():\n    buf = [0] * 50000\n    return len(buf)\n",
            "f", [], 0)
        self.assertEqual(row["verdict"], "MEMORY")

    def test_memory(self):
        t = bank.TASKS[6]
        row = brief(6, t["bugs"][2][2], [1], 0)
        self.assertEqual(row["verdict"], "MEMORY")
        self.assertEqual(row["exc_type"], "MemoryError")

    def test_runtime_rejected_bad_result(self):
        t = bank.TASKS[10]
        row = brief(10, t["bugs"][3][2], [[1], 2], [1])
        self.assertEqual(row["verdict"], "REJECTED")
        self.assertEqual(row["exc_type"], "bad_result")

    def test_import_blocked_at_runtime_even_if_check_is_bypassed(self):
        row = task_model.run_case(
            "def f(a):\n    import os\n    return a\n", "f", [1], 1)
        self.assertEqual(row["verdict"], "ERROR")
        self.assertEqual(row["exc_type"], "ImportError")

    def test_import_of_a_builtin_module_is_blocked(self):
        # os is not even built, which would hide a broken import ban.  The
        # `builtins` module does exist, so this can only fail because the
        # lockdown replaced __import__ (the import-ban mutation's red test).
        row = task_model.run_case(
            "def f(a):\n    import builtins\n    return a\n", "f", [1], 1)
        self.assertEqual(row["verdict"], "ERROR")
        self.assertEqual(row["exc_type"], "ImportError")

    def test_open_blocked_at_runtime(self):
        row = task_model.run_case(
            "def f(a):\n    return open('x')\n", "f", [1], 1)
        self.assertEqual(row["verdict"], "ERROR")
        self.assertEqual(row["exc_type"], "ImportError")

    def test_bool_is_not_int(self):
        row = task_model.run_case("def f(a):\n    return True\n", "f", [1], 1)
        self.assertEqual(row["verdict"], "FAIL")

    def test_long_repr_is_truncated(self):
        row = task_model.run_case(
            "def f():\n    return [111] * 64\n", "f", [], [])
        self.assertEqual(row["verdict"], "FAIL")
        self.assertTrue(row["trunc"])
        self.assertEqual(len(row["got_repr"]), 256)

    def test_result_str_over_limit_is_rejected(self):
        row = task_model.run_case(
            "def f(s):\n    return s + s\n", "f", ["x" * 200], "")
        self.assertEqual(row["verdict"], "REJECTED")
        self.assertEqual(row["exc_type"], "bad_result")

    def test_one_memory_bomb_does_not_poison_the_next_case(self):
        bomb = "def f(a):\n    return [0] * 100000000\n"
        row1 = task_model.run_case(bomb, "f", [1], 0)
        row2 = task_model.run_case("def f(a):\n    return a + 1\n",
                                   "f", [1], 2)
        self.assertEqual(row1["verdict"], "MEMORY")
        self.assertEqual(row2["verdict"], "PASS")


@unittest.skipUnless(HAVE_MODEL, "MicroPython model not built")
class AbRules(unittest.TestCase):
    def test_same_case_twice_is_identical(self):
        task = bank.task_dict(9)
        case = task["cases"][1]
        a = task_model.run_case(task["src"], task["entry"], case["args"],
                                case["expect"], case["case_id"])
        b = task_model.run_case(task["src"], task["entry"], case["args"],
                                case["expect"], case["case_id"])
        self.assertEqual(a["got_repr"], b["got_repr"])
        self.assertEqual(a["verdict"], b["verdict"])


class WirePayload(unittest.TestCase):
    """S2-09: a payload that is not a literal is REJECTED before it is run.

    The test builds the payload text by hand, i.e. it bypasses task_check on
    purpose -- that is the injection path the review found.
    """

    def test_non_literal_payload_is_rejected_before_running(self):
        row = task_model.run_wire_case(
            "def f(x):\n    return x\n", "(([__import__('os').system('x')],), 1)")
        self.assertEqual(row["verdict"], "REJECTED")
        self.assertEqual(row["exc_type"], "payload_not_literal")
        self.assertIn("not a literal", row["reject"])

    @unittest.skipUnless(HAVE_MODEL, "MicroPython model not built")
    def test_literal_payload_runs(self):
        row = task_model.run_wire_case(
            "def f(x):\n    return x + 1\n", "((2,), 3)")
        self.assertEqual(row["verdict"], "PASS", row)

    @unittest.skipUnless(HAVE_MODEL, "MicroPython model not built")
    def test_payload_shape_is_checked(self):
        row = task_model.run_wire_case("def f():\n    return 1\n", "(1, 2)")
        self.assertEqual(row["verdict"], "REJECTED")
        self.assertEqual(row["exc_type"], "payload_shape")


class ModelMeta(unittest.TestCase):
    @unittest.skipUnless(HAVE_MODEL, "MicroPython model not built")
    def test_version_is_the_pinned_tag(self):
        v = task_model.model_version()
        self.assertIn("1.29.0", v, v)

    def test_missing_model_raises_actionable_error(self):
        old = task_model.MODEL
        task_model.MODEL = "/nonexistent/micropython"
        try:
            with self.assertRaises(RuntimeError) as cm:
                task_model.run_case("def f():\n    return 1\n", "f", [], 1)
            self.assertIn("build_unix_model.sh", str(cm.exception))
        finally:
            task_model.MODEL = old


if __name__ == "__main__":
    unittest.main()
