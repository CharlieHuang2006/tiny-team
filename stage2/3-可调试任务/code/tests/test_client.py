import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import task_client  # noqa: E402
from bank import tasks as bank  # noqa: E402


class StrictEq(unittest.TestCase):
    def test_bool_is_not_int(self):
        self.assertFalse(task_client.strict_eq(True, 1))
        self.assertTrue(task_client.strict_eq(True, True))

    def test_list_and_tuple_differ(self):
        self.assertFalse(task_client.strict_eq([1, 2], (1, 2)))

    def test_nested(self):
        self.assertTrue(task_client.strict_eq([[1], [2, 3]], [[1], [2, 3]]))
        self.assertFalse(task_client.strict_eq([[1], [2, 3]], [[1], [3, 2]]))


class CpythonTruth(unittest.TestCase):
    def test_reference_values(self):
        task = bank.task_dict(8)
        for case in task["cases"]:
            ok, val = task_client.cp_truth(task["src"], task["entry"],
                                           case["args"])
            self.assertTrue(ok, val)
            self.assertTrue(task_client.strict_eq(val, case["expect"]))

    def test_exception_is_reported_not_raised(self):
        ok, val = task_client.cp_truth("def f(a):\n    return a[0]\n",
                                       "f", [[]])
        self.assertFalse(ok)
        self.assertIn("IndexError", str(val))


class SolutionRun(unittest.TestCase):
    def test_reference_solution_runs_clean(self):
        t = bank.TASKS[1]
        rows, overall, reasons = task_client.run_solution(1, "ref", t["ref"])
        self.assertEqual(reasons, [])
        self.assertEqual(overall, "PASS")
        self.assertTrue(all(r["verdict"] == "PASS" for r in rows))

    def test_rejected_solution_is_not_run(self):
        t = bank.TASKS[1]
        name, expect, src, _note = t["bugs"][2]      # imports_os
        rows, overall, reasons = task_client.run_solution(1, name, src)
        self.assertEqual(overall, "REJECTED")
        self.assertTrue(reasons)
        self.assertTrue(all(r["verdict"] == "REJECTED" for r in rows))
        self.assertTrue(all(r["reject"] for r in rows))


class EndToEnd(unittest.TestCase):
    def test_pack_run_reply_roundtrip(self):
        import task_pack
        import task_model
        if not task_model.available():
            self.skipTest("MicroPython model not built")
        task = bank.task_dict(8)
        frames = task_pack.pack_task(task)
        back = task_pack.unpack_task(frames)
        self.assertEqual(back["src"], task["src"])
        self.assertEqual(back["cases"], task["cases"])
        rows = []
        for case in back["cases"][:2]:
            row = task_model.run_case(back["src"], back["entry"], case["args"],
                                      case["expect"], case["case_id"])
            rows.append(row)
            wire = task_pack.pack_reply(back["task_id"], case["case_id"], row)
            parsed = task_pack.parse_reply(wire)
            self.assertEqual(parsed["verdict"], row["verdict"])
            self.assertEqual(parsed["got_repr"], row["got_repr"])
            self.assertEqual(parsed["ms"], row["ms"])
        self.assertTrue(all(r["verdict"] == "PASS" for r in rows))


if __name__ == "__main__":
    unittest.main()
