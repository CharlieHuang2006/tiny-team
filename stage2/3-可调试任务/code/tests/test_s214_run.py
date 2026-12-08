"""S2-14 step 1: one row per (task, case) for a Logos task set, no board.

The dry run has to answer three questions without a serial port:
  * what the model said (A and B, paired exactly like the board run),
  * what CPython says the right answer is (S2-15's triage needs both),
  * whether a broken task is a row or a crash (it must be a row).
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import s214_run       # noqa: E402
import task_model     # noqa: E402

ROW_KEYS = {"task_id", "case_id", "set", "expect", "final", "va", "vb",
            "got_sha", "model_verdict", "model_got_sha", "cpython_got_repr",
            "run", "seq"}

GOOD = {
    "task_id": 9001,
    "entry": "double",
    "src": "def double(x):\n    return x * 2\n",
    "cases": [
        {"case_id": 0, "args": [21], "expect": 42},
        {"case_id": 1, "args": [-3], "expect": -6},
    ],
}
WRONG = {
    "task_id": 9002,
    "entry": "double",
    "src": "def double(x):\n    return x + 2\n",
    "cases": [{"case_id": 0, "args": [21], "expect": 42}],
}
BAD = {
    "task_id": 9003,
    "entry": "double",
    "src": "def double(x):\n    import os\n    return x * 2\n",
    "cases": [{"case_id": 0, "args": [21], "expect": 42}],
}


def write_set(tasks):
    """A task directory shaped like 实操测试数据/S2-12/v2/."""
    d = tempfile.mkdtemp(prefix="s214-set-")
    for t in tasks:
        with open(os.path.join(d, "%d.json" % t["task_id"]), "w",
                  encoding="utf-8") as f:
            json.dump(t, f)
    with open(os.path.join(d, "MANIFEST-v2.sha256"), "w") as f:
        f.write("not a task\n")
    return d


class LoadSet(unittest.TestCase):
    def setUp(self):
        self.dir = write_set([WRONG, GOOD])
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_tasks_are_sorted_by_id_and_non_json_files_are_ignored(self):
        tasks, problems = s214_run.load_set(self.dir)
        self.assertEqual([t["task_id"] for t in tasks], [9001, 9002])
        self.assertEqual(problems, [])

    def test_task_id_must_match_the_file_name(self):
        d = tempfile.mkdtemp(prefix="s214-bad-")
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "9004.json"), "w", encoding="utf-8") as f:
            json.dump(GOOD, f)
        tasks, problems = s214_run.load_set(d)
        self.assertEqual(tasks, [])
        self.assertEqual(len(problems), 1)
        self.assertIn("task_id", problems[0]["reasons"][0])

    def test_a_task_that_fails_task_check_is_reported(self):
        d = write_set([BAD])
        self.addCleanup(shutil.rmtree, d, True)
        tasks, problems = s214_run.load_set(d)
        self.assertEqual([t["task_id"] for t in tasks], [9003])
        self.assertEqual(problems[0]["task_id"], 9003)
        self.assertTrue(problems[0]["reasons"])


@unittest.skipUnless(task_model.available(), "MicroPython model not built")
class DryRows(unittest.TestCase):
    def test_pass_row_has_all_columns_and_agrees_with_cpython(self):
        rows = s214_run.dry_rows([GOOD], "S2-12")
        self.assertEqual(len(rows), 2)
        row = rows[0]
        self.assertEqual(set(row), ROW_KEYS)
        self.assertEqual(row["set"], "S2-12")
        self.assertEqual(row["task_id"], 9001)
        self.assertEqual(row["case_id"], 0)
        self.assertEqual(row["expect"], 42)
        self.assertEqual(row["final"], "PASS")
        self.assertEqual((row["va"], row["vb"]), ("PASS", "PASS"))
        self.assertEqual(row["model_verdict"], "PASS")
        self.assertEqual(len(row["got_sha"]), 64)
        self.assertEqual(row["got_sha"], row["model_got_sha"])
        self.assertEqual(row["cpython_got_repr"], "42")
        self.assertIsNone(row["seq"])
        self.assertRegex(row["run"], r"^[0-9a-f]{16}$")

    def test_one_run_per_task_not_per_case(self):
        rows = s214_run.dry_rows([GOOD], "S2-12")
        self.assertEqual(rows[0]["run"], rows[1]["run"])

    def test_wrong_answer_keeps_cpython_truth_visible(self):
        row = s214_run.dry_rows([WRONG], "S2-17")[0]
        self.assertEqual(row["final"], "FAIL")
        self.assertEqual(row["model_verdict"], "FAIL")
        self.assertEqual(row["cpython_got_repr"], "23")
        self.assertNotEqual(row["got_sha"], "-")

    def test_rejected_task_is_a_row_not_a_crash(self):
        rows = s214_run.dry_rows([BAD], "S2-12")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["final"], "REJECTED")
        self.assertEqual((rows[0]["va"], rows[0]["vb"]),
                         ("REJECTED", "REJECTED"))
        self.assertEqual(rows[0]["got_sha"], "-")
        # CPython still says what the right answer is, even though the sandbox
        # refuses the source: that difference is exactly what S2-15 triages.
        self.assertEqual(rows[0]["cpython_got_repr"], "42")


class CpythonView(unittest.TestCase):
    def test_a_timeout_is_asked_again_once(self):
        calls = []

        def fake(src, entry, args, timeout=None):
            calls.append(timeout)
            return (False, "CPythonTimeout") if len(calls) == 1 else (True, [])

        with mock.patch("task_client.cp_truth", side_effect=fake):
            text, ok, val = s214_run.cpython_view(GOOD, GOOD["cases"][0])
        self.assertEqual(len(calls), 2)
        self.assertEqual(text, "[]")
        self.assertTrue(ok)
        self.assertEqual(calls[0], s214_run.CPYTHON_WALL_S)

    def test_a_real_exception_is_not_retried(self):
        calls = []

        def fake(src, entry, args, timeout=None):
            calls.append(1)
            return False, "IndexError: list index out of range"

        with mock.patch("task_client.cp_truth", side_effect=fake):
            text, ok, _val = s214_run.cpython_view(GOOD, GOOD["cases"][0])
        self.assertEqual(len(calls), 1)
        self.assertIsNone(text)
        self.assertFalse(ok)


class Summary(unittest.TestCase):
    def test_counts_rows_finals_and_disagreements(self):
        rows = [
            dict(task_id=1, case_id=0, set="S2-12", expect=42, final="PASS",
                 va="PASS", vb="PASS", got_sha="-", model_verdict="PASS",
                 model_got_sha="-", cpython_got_repr="42", run="0" * 16,
                 seq=None),
            dict(task_id=1, case_id=1, set="S2-12", expect=7, final="FAIL",
                 va="FAIL", vb="FAIL", got_sha="-", model_verdict="FAIL",
                 model_got_sha="-", cpython_got_repr="9", run="0" * 16,
                 seq=None),
        ]
        s = s214_run.summarize(rows, problems=[])
        self.assertEqual(s["rows"], 2)
        self.assertEqual(s["finals"], {"PASS": 1, "FAIL": 1})
        self.assertEqual(len(s["cpython_mismatch"]), 1)
        self.assertEqual(s["cpython_mismatch"][0]["case_id"], 1)


@unittest.skipUnless(task_model.available(), "MicroPython model not built")
class DryMain(unittest.TestCase):
    def setUp(self):
        self.setdir = write_set([GOOD, WRONG])
        self.out = tempfile.mkdtemp(prefix="s214-out-")
        self.addCleanup(shutil.rmtree, self.setdir, True)
        self.addCleanup(shutil.rmtree, self.out, True)

    def test_dry_writes_the_named_jsonl_with_the_set_column(self):
        out = os.path.join(self.out, "S2-14-dry.jsonl")
        rc = s214_run.main(["--dry", "--set-dir", self.setdir, "--set",
                            "S2-12", "--out", out, "--quiet"])
        self.assertTrue(os.path.isfile(out))
        with open(out, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(rows), 3)
        self.assertEqual({r["set"] for r in rows}, {"S2-12"})
        self.assertEqual({r["task_id"] for r in rows}, {9001, 9002})
        # A wrong answer is not a failure of the run: the point is the row.
        self.assertEqual(rc, 0)

    def test_dry_never_opens_a_serial_port(self):
        real_open = os.open

        def refuse_serial(path, *a, **k):
            if str(path).startswith("/dev/"):
                raise AssertionError("dry run opened %s" % path)
            return real_open(path, *a, **k)

        with mock.patch("os.open", side_effect=refuse_serial):
            rc = s214_run.main(["--dry", "--set-dir", self.setdir,
                                "--set", "S2-12",
                                "--out", os.path.join(self.out,
                                                      "S2-14-dry.jsonl"),
                                "--quiet"])
        self.assertEqual(rc, 0)

    def test_set_defaults_to_the_parent_directory_name(self):
        base = tempfile.mkdtemp(prefix="s214-base-")
        self.addCleanup(shutil.rmtree, base, True)
        setdir = os.path.join(base, "S2-17", "v2")
        os.makedirs(setdir)
        with open(os.path.join(setdir, "9001.json"), "w",
                  encoding="utf-8") as f:
            json.dump(GOOD, f)
        rows, _ = s214_run.run_dry(setdir, None)
        self.assertEqual(rows[0]["set"], "S2-17")

    def test_two_set_dirs_go_into_one_file_with_their_own_names(self):
        base = tempfile.mkdtemp(prefix="s214-two-")
        self.addCleanup(shutil.rmtree, base, True)
        dirs = []
        for name in ("S2-12", "S2-17"):
            d = os.path.join(base, name, "v2")
            os.makedirs(d)
            with open(os.path.join(d, "9001.json"), "w",
                      encoding="utf-8") as f:
                json.dump(GOOD, f)
            dirs.append(d)
        out = os.path.join(self.out, "S2-14-dry.jsonl")
        rc = s214_run.main(["--dry", "--set-dir", dirs[0], "--set-dir",
                            dirs[1], "--out", out, "--quiet"])
        self.assertEqual(rc, 0)
        with open(out, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(rows), 4)
        self.assertEqual(sorted({r["set"] for r in rows}), ["S2-12", "S2-17"])
        self.assertEqual([r["set"] for r in rows],
                         ["S2-12"] * 2 + ["S2-17"] * 2)


if __name__ == "__main__":
    unittest.main()
