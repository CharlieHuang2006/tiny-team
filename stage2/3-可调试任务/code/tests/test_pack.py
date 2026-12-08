import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import task_pack  # noqa: E402
from bank import tasks as bank  # noqa: E402


class PackTask(unittest.TestCase):
    def task(self, tid=1):
        return bank.task_dict(tid)

    def test_roundtrip(self):
        task = self.task(1)
        frames = task_pack.pack_task(task)
        back = task_pack.unpack_task(frames)
        self.assertEqual(back["task_id"], task["task_id"])
        self.assertEqual(back["src"], task["src"])
        self.assertEqual(back["entry"], task["entry"])
        self.assertEqual(back["cases"], task["cases"])

    def test_every_frame_under_240(self):
        for tid in sorted(bank.TASKS):
            for line in task_pack.pack_task(bank.task_dict(tid)):
                self.assertLessEqual(len(line), 240, line)

    def test_every_line_is_ascii(self):
        for line in task_pack.pack_task(self.task(7)):
            line.encode("ascii")

    def test_wire_has_lf_on_every_frame(self):
        lines = task_pack.pack_task(self.task())
        wire = task_pack.wire(lines)
        self.assertEqual(wire.count("\n"), len(lines))
        self.assertTrue(wire.endswith("\n"))

    def test_mtu_carries_the_dispatch_id_when_named(self):
        task = self.task(1)
        task["run"] = "00112233445566aa"
        frames = task_pack.pack_task(task)
        self.assertEqual(frames[0].split("|")[4], "00112233445566aa")
        self.assertEqual(task_pack.unpack_task(frames)["run"],
                         "00112233445566aa")

    def test_mtu_without_a_run_still_means_sha16(self):
        frames = task_pack.pack_task(self.task(1))
        self.assertEqual(len(frames[0].split("|")), 4)
        self.assertNotIn("run", task_pack.unpack_task(frames))

    def test_a_bad_run_id_is_refused_before_it_reaches_the_wire(self):
        task = self.task(1)
        for bad in ("ABCDEF0123456789", "123", "00112233445566ag"):
            task["run"] = bad
            with self.assertRaises(ValueError):
                task_pack.pack_task(task)

    def test_missing_shard_rejected(self):
        lines = task_pack.pack_task(self.task())
        for i, line in enumerate(lines):
            if line.startswith("MTS|1|0|"):
                broken = lines[:i] + lines[i + 1:]
                break
        with self.assertRaises(ValueError) as cm:
            task_pack.unpack_task(broken)
        self.assertIn("shards", str(cm.exception))

    def test_tampered_source_rejected(self):
        lines = task_pack.pack_task(self.task())
        out = []
        for line in lines:
            if line.startswith("MTS|1|0|"):
                head, b64 = line.rsplit("|", 1)
                line = head + "|" + ("A" if b64[0] != "A" else "B") + b64[1:]
            out.append(line)
        with self.assertRaises(ValueError):
            task_pack.unpack_task(out)

    def test_case_sha_is_checked_not_trusted(self):
        task = self.task(2)
        lines = task_pack.pack_task(task)
        bad = []
        for line in lines:
            if line.startswith("MTC|2|0|"):
                f = line.split("|")
                f[4] = "0" * 64
                line = "|".join(f)
            bad.append(line)
        with self.assertRaises(ValueError) as cm:
            task_pack.unpack_task(bad)
        self.assertIn("case 0", str(cm.exception))

    def test_large_source_is_sharded(self):
        task = self.task(1)
        task["src"] = task["src"] + "\n" * 300
        frames = task_pack.pack_task(task)
        shards = [f for f in frames if f.startswith("MTS|")]
        self.assertGreater(len(shards), 1)
        self.assertEqual(task_pack.unpack_task(frames)["src"], task["src"])


class Reply(unittest.TestCase):
    def test_pass_roundtrip(self):
        row = dict(verdict="PASS", got_repr="[3, 7, 5]", exc_type=None,
                   exc_line=None, ms=12, trunc=False)
        back = task_pack.parse_reply(task_pack.pack_reply(10, 2, row))
        self.assertEqual(back["verdict"], "PASS")
        self.assertEqual(back["got_repr"], "[3, 7, 5]")
        self.assertEqual(back["ms"], 12)

    def test_error_carries_type_and_line(self):
        row = dict(verdict="ERROR", got_repr=None, exc_type="IndexError",
                   exc_line=3, ms=1, trunc=False)
        back = task_pack.parse_reply(task_pack.pack_reply(1, 0, row))
        self.assertEqual(back["exc_type"], "IndexError")
        self.assertEqual(back["exc_line"], 3)
        self.assertIsNone(back["got_repr"])

    def test_long_output_is_sharded_and_trunc_flag_kept(self):
        row = dict(verdict="FAIL", got_repr="x" * 256, exc_type=None,
                   exc_line=None, ms=2, trunc=True)
        frames = task_pack.pack_reply(1, 0, row)
        self.assertGreater(len([f for f in frames if f.startswith("MTB|")]), 1)
        back = task_pack.parse_reply(frames)
        self.assertEqual(back["got_repr"], "x" * 256)
        self.assertTrue(back["trunc"])

    def test_reply_sha_checked(self):
        row = dict(verdict="PASS", got_repr="42", exc_type=None,
                   exc_line=None, ms=1, trunc=False)
        frames = task_pack.pack_reply(1, 0, row)
        bad = []
        for line in frames:
            if line.startswith("MTB|"):
                line = line[:-4] + "AAAA"
            bad.append(line)
        with self.assertRaises(ValueError):
            task_pack.parse_reply(bad)

    def test_unknown_verdict_rejected(self):
        line = "MTR|1|0|PASSISH|-|-|0|0|0|-"
        with self.assertRaises(ValueError):
            task_pack.parse_reply([line])


class Final(unittest.TestCase):
    def test_same_is_same(self):
        self.assertEqual(task_pack.final_verdict("PASS", "PASS", "1", "1"),
                         "PASS")

    def test_verdict_disagreement_is_mismatch(self):
        self.assertEqual(task_pack.final_verdict("PASS", "FAIL", "1", "1"),
                         "RUN_MISMATCH")

    def test_output_disagreement_is_mismatch(self):
        self.assertEqual(task_pack.final_verdict("PASS", "PASS", "1", "2"),
                         "RUN_MISMATCH")

    def test_missing_judge_is_error_not_pass(self):
        self.assertEqual(task_pack.final_verdict(None, "PASS", None, "1"),
                         "ERROR")

    def test_pack_final_never_says_pass_on_mismatch(self):
        line = task_pack.pack_final(1, 0, "PASS", "PASS", "1", "2")
        self.assertTrue(line.startswith("MTF|1|0|RUN_MISMATCH|"), line)


if __name__ == "__main__":
    unittest.main()
