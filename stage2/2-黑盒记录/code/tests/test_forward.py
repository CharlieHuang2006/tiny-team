"""Restart behaviour is the product: no duplicate lines, no skipped lines."""
import hashlib
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bb_forward as F  # noqa: E402
import bb_model as M    # noqa: E402

L1 = b"[2026-11-29 01:30][Atlas][S2-01 \xe5\x81\x9a\xe4\xba\x8b][\xe8\xbf\x9b\xe8\xa1\x8c]\n"
L2 = b"[2026-11-29 01:40][Atlas][S2-02 \xe5\x81\x9a\xe4\xba\x8b][\xe5\xbc\x80\xe5\xa7\x8b]\n"
L3 = (b"[2026-11-29 01:50][Gary][a line long enough to need two fragments "
      b"because it is deliberately filled with text that keeps going and going "
      b"past the one hundred and twenty eight byte chunk boundary][\xe8\xbf\x9b\xe8\xa1\x8c]\n")


class Forward(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.hb = os.path.join(self.dir, "heartbeat.md")
        self.state = os.path.join(self.dir, "state.json")
        self.out = os.path.join(self.dir, "frames.bin")
        self.shadow = os.path.join(self.dir, "shadow.jsonl")
        with open(self.hb, "wb") as f:
            f.write(L1 + L2)

    def tearDown(self):
        self.tmp.cleanup()

    def run_once(self, now=1700000000000, limit=None):
        return F.forward_once(self.hb, self.state, self.out, self.shadow,
                              now_ms=now, limit=limit)

    def shadow_rows(self):
        with open(self.shadow, "r", encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def out_bytes(self):
        with open(self.out, "rb") as f:
            return f.read()

    def test_first_pass_sends_both_lines(self):
        s = self.run_once()
        self.assertEqual((s["lines"], s["messages"]), (2, 2))
        self.assertEqual(len(self.shadow_rows()), 2)
        self.assertEqual(s["offset"], len(L1) + len(L2))
        self.assertEqual(s["bytes_pending"], 0)

    def test_second_pass_sends_nothing(self):
        self.run_once()
        before = self.out_bytes()
        s = self.run_once(now=1700000009999)
        self.assertEqual((s["lines"], s["messages"], s["frames"]), (0, 0, 0))
        self.assertEqual(self.out_bytes(), before)
        self.assertEqual(len(self.shadow_rows()), 2)

    def test_appended_line_is_the_only_new_one(self):
        self.run_once()
        with open(self.hb, "ab") as f:
            f.write(L3)
        s = self.run_once(now=1700000005000)
        self.assertEqual(s["messages"], 1)
        rows = self.shadow_rows()
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[2]["sha256"], hashlib.sha256(L3.rstrip(b"\n")).hexdigest())

    def test_frames_carry_the_line_payload(self):
        self.run_once()
        rows = self.shadow_rows()
        self.assertEqual(rows[0]["sha256"],
                         hashlib.sha256(L1.rstrip(b"\n")).hexdigest())
        with open(self.out, "rb") as f:
            raws = [x + b"\n" for x in f.read().split(b"\n") if x]
        self.assertEqual(len(raws), 2)          # one fragment per short line
        payloads = [M.parse_frame(r)["chunk"] for r in raws]
        self.assertEqual(payloads, [L1.rstrip(b"\n"), L2.rstrip(b"\n")])

    def test_partial_line_waits_and_then_arrives_once(self):
        with open(self.hb, "ab") as f:
            f.write(L3[:60])
        s = self.run_once()
        self.assertEqual(s["messages"], 2)          # still just L1 + L2
        self.assertEqual(s["bytes_pending"], 60)
        with open(self.hb, "ab") as f:
            f.write(L3[60:])
        s = self.run_once(now=1700000006000)
        self.assertEqual(s["messages"], 1)
        self.assertEqual(s["bytes_pending"], 0)
        self.assertEqual(len(self.shadow_rows()), 3)

    def test_limit_does_not_skip(self):
        s = self.run_once(limit=1)
        self.assertEqual(s["messages"], 1)
        s = self.run_once(now=1700000007000)
        self.assertEqual(s["messages"], 1)
        self.assertEqual(len(self.shadow_rows()), 2)
        self.assertEqual(s["bytes_pending"], 0)

    def test_replaced_file_is_refused(self):
        self.run_once()
        with open(self.hb, "wb") as f:
            f.write(b"X" * 10 + L1[len(b"X" * 10):] + L2)   # same length new prefix
        with self.assertRaises(F.RotationError):
            self.run_once(now=1700000008000)

    def test_truncated_file_is_refused(self):
        self.run_once()
        with open(self.hb, "wb") as f:
            f.write(L1)
        with self.assertRaises(F.RotationError):
            self.run_once(now=1700000009000)

    def test_cli_refuses_live_mode(self):
        rc = F.main(["--heartbeat", self.hb, "--state", self.state,
                     "--out", self.out, "--shadow", self.shadow])
        self.assertEqual(rc, 2)

    def test_cli_dry_run_reports_json(self):
        rc = F.main(["--heartbeat", self.hb, "--state", self.state,
                     "--out", self.out, "--shadow", self.shadow,
                     "--dry-run", "--json"])
        self.assertEqual(rc, 0)

    def test_cli_refuses_rotation_with_exit_3(self):
        self.run_once()
        with open(self.hb, "wb") as f:
            f.write(L1)
        rc = F.main(["--heartbeat", self.hb, "--state", self.state,
                     "--out", self.out, "--shadow", self.shadow, "--dry-run"])
        self.assertEqual(rc, 3)


if __name__ == "__main__":
    unittest.main()
