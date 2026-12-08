import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import task_check  # noqa: E402
from bank import tasks as bank  # noqa: E402


class CheckSchema(unittest.TestCase):
    def good(self):
        return {"task_id": 1, "entry": "f",
                "src": "def f(a):\n    return a\n",
                "cases": [{"case_id": 0, "args": [1], "expect": 1}]}

    def test_good_task_accepted(self):
        self.assertEqual(task_check.check(self.good()), [])

    def test_missing_keys(self):

        t = self.good()
        del t["entry"]
        self.assertTrue(any("entry" in r for r in task_check.check(t)))

    def test_unknown_key(self):
        t = self.good()
        t["note"] = "x"
        self.assertTrue(any("unknown keys" in r for r in task_check.check(t)))

    def test_float_literal_rejected(self):
        t = self.good()
        t["src"] = "def f(a):\n    return a * 1.5\n"
        why = task_check.check(t)
        self.assertTrue(any("float literal" in r for r in why), why)

    def test_true_division_rejected(self):
        t = self.good()
        t["src"] = "def f(a):\n    return a / 2\n"
        why = task_check.check(t)
        self.assertTrue(any("float division" in r for r in why), why)

    def test_floor_division_allowed(self):
        t = self.good()
        t["src"] = "def f(a):\n    return a // 2\n"
        self.assertEqual(task_check.check(t), [])

    def test_import_rejected(self):
        t = self.good()
        t["src"] = "import os\n\n\ndef f(a):\n    return a\n"
        why = task_check.check(t)
        self.assertTrue(any("'import'" in r for r in why), why)

    def test_from_import_rejected(self):
        t = self.good()
        t["src"] = "from sys import path\n\n\ndef f(a):\n    return a\n"
        why = task_check.check(t)
        self.assertTrue(any("'from'" in r for r in why), why)

    def test_open_rejected(self):
        t = self.good()
        t["src"] = "def f(a):\n    return open('x')\n"
        why = task_check.check(t)
        self.assertTrue(any("'open'" in r for r in why), why)

    def test_introspection_rejected(self):
        for name in ("getattr", "setattr", "globals", "eval", "exec",
                     "compile", "memoryview", "class"):
            t = self.good()
            t["src"] = "def f(a):\n    return %s\n" % name
            why = task_check.check(t)
            self.assertTrue(any(name in r for r in why), (name, why))

    def test_names_in_strings_are_fine(self):
        t = self.good()
        t["src"] = "def f(a):\n    return 'open import class'\n"
        self.assertEqual(task_check.check(t), [])

    def test_entry_must_exist(self):
        t = self.good()
        t["entry"] = "g"
        why = task_check.check(t)
        self.assertTrue(any("def g" in r for r in why), why)

    def test_int_range(self):
        t = self.good()
        t["cases"][0]["args"] = [2 ** 31]
        why = task_check.check(t)
        self.assertTrue(any("outside" in r for r in why), why)

    def test_bad_value_type(self):
        t = self.good()
        t["cases"][0]["expect"] = {"a": 1}
        why = task_check.check(t)
        self.assertTrue(any("not one of" in r for r in why), why)

    def test_bool_and_int_are_distinct_types(self):
        t = self.good()
        t["cases"][0]["expect"] = True
        self.assertEqual(task_check.check(t), [])

    def test_duplicate_case_id(self):
        t = self.good()
        t["cases"].append({"case_id": 0, "args": [2], "expect": 2})
        why = task_check.check(t)
        self.assertTrue(any("duplicate" in r for r in why), why)

    def test_empty_cases(self):
        t = self.good()
        t["cases"] = []
        why = task_check.check(t)
        self.assertTrue(any("non-empty" in r for r in why), why)


class CheckBank(unittest.TestCase):
    def test_every_reference_is_accepted(self):
        for tid in sorted(bank.TASKS):
            self.assertEqual(task_check.check(bank.task_dict(tid)), [], tid)

    def test_only_advertised_rejections_are_rejected(self):
        for tid in sorted(bank.TASKS):
            for name, expect, src, _note in bank.TASKS[tid]["bugs"]:
                why = task_check.check(bank.task_dict(tid, src=src))
                if name == "returns_dict":
                    # Rejected at run time (result type), not at pack time.
                    self.assertEqual(why, [], (tid, name))
                    continue
                self.assertEqual(bool(why), expect == "REJECTED",
                                 (tid, name, why))


if __name__ == "__main__":
    unittest.main()

class PayloadLiteral(unittest.TestCase):
    """S2-09: the wire payload must be a literal parse tree.

    The board refuses one that is not; these are the same refusals on the Mac,
    so a payload that could run with full builtins never gets that far.
    """

    def good(self):
        return repr((([1, 3], "ab", True, None, (2, -4)), 6))

    def test_a_bank_payload_is_literal(self):
        self.assertEqual(task_check.literal_payload_reasons(self.good()), [])

    def test_every_injection_shape_is_refused(self):
        bad = [
            "(([__import__('os')],), 1)",
            "(([open('/usb/s2/x')],), 1)",
            "(([getattr((), '__class__')],), 1)",
            "(([eval('1+1')],), 1)",
            "(([1 + 1],), 2)",
            "(([x],), 1)",
            "(([1.5],), 1)",
            "(([b'ab'],), 1)",
            "(({1: 2},), 1)",
            "(([1][0],), 1)",
            "(([i for i in [1]],), 1)",
            "(([-x],), 1)",
        ]
        for text in bad:
            with self.subTest(payload=text):
                self.assertTrue(task_check.literal_payload_reasons(text),
                                text)

    def test_out_of_range_int_is_refused(self):
        self.assertTrue(task_check.literal_payload_reasons(
            "(([2 ** 31],), 1)"))
        self.assertTrue(task_check.literal_payload_reasons(
            "(([2147483648],), 1)"))

    def test_first_def_is_the_board_rule(self):
        src = "def helper():\n    return 1\n\n\ndef main():\n    return 2\n"
        self.assertEqual(task_check.first_def(src), "helper")
        t = {"task_id": 1, "entry": "main", "src": src,
             "cases": [{"case_id": 0, "args": [], "expect": 2}]}
        self.assertTrue(any("first def" in r for r in task_check.check(t)))
