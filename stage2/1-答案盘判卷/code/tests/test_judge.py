"""Verdicts: what PASS / FAIL / UNKNOWN / ERROR mean, and when a session speaks."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import judge_model as J  # noqa: E402


def lib(*entries):
    return J.pack_library(entries)


class Verdicts(unittest.TestCase):
    def setUp(self):
        self.lib = lib((1, 0, J.NORM_EXACT, J.out_hash(J.NORM_EXACT, b"42\n")),
                       (1, 1, J.NORM_RSTRIP, J.out_hash(J.NORM_RSTRIP, b"a\nb\n")))

    def test_pass(self):
        v = J.judge(self.lib, 1, 0, b"42\n")
        self.assertEqual(v["verdict"], "PASS")

    def test_fail_is_not_pass(self):
        v = J.judge(self.lib, 1, 0, b"43\n")
        self.assertEqual(v["verdict"], "FAIL")

    def test_unknown_is_not_fail(self):
        v = J.judge(self.lib, 9, 9, b"whatever")
        self.assertEqual(v["verdict"], "UNKNOWN")

    def test_rstrip_case(self):
        self.assertEqual(J.judge(self.lib, 1, 1, b"a  \nb\t\n")["verdict"], "PASS")
        self.assertEqual(J.judge(self.lib, 1, 1, b"a\nc\n")["verdict"], "FAIL")

    def test_pair_rules(self):
        a = dict(verdict="PASS", got_sha=bytes(32), judge="A")
        b = dict(verdict="FAIL", got_sha=bytes(32), judge="B")
        self.assertEqual(J.pair_verdict(a, b), "JUDGE_MISMATCH")
        self.assertEqual(J.pair_verdict(a, None), "ERROR")
        self.assertEqual(J.pair_verdict(a, a), "PASS")

    def test_mismatch_never_becomes_pass(self):
        a = dict(verdict="PASS", got_sha=bytes(32), judge="A")
        line = J.assemble_reply(5, 1, 0, a, dict(verdict="FAIL", got_sha=bytes(32),
                                                 judge="B"))
        parsed = J.parse(line)
        self.assertEqual(parsed["t"], "ASM")
        # the disagreement is reported as a disagreement: there is no verdict
        # field at all, so nothing can read it as PASS
        self.assertNotIn("verdict", parsed)
        self.assertEqual((parsed["a"], parsed["b"]), ("PASS", "FAIL"))


class Sessions(unittest.TestCase):
    def setUp(self):
        self.lib = lib((4, 0, J.NORM_EXACT, J.out_hash(J.NORM_EXACT, b"ok\n")))

    def feed_all(self, frames, judge_id="B"):
        s = J.Session(self.lib, judge_id)
        out = []
        for f in frames:
            r = s.feed(f)
            if r:
                out.append(J.parse(r))
        return out

    def test_happy_path(self):
        frames = J.frames_for_submission(1, 4, 0, b"ok\n")
        got = self.feed_all(frames)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["verdict"], got[0]["judge"]), ("PASS", "B"))

    def test_length_mismatch_is_error(self):
        frames = J.frames_for_submission(2, 4, 0, b"ok\n")
        frames[0] = J.request_frame(2, 4, 0, b"ok!\n")
        got = self.feed_all(frames)
        self.assertEqual(got[0]["verdict"], "ERROR")

    def test_digest_mismatch_is_error(self):
        frames = J.frames_for_submission(3, 4, 0, b"ok\n")
        parts = frames[0].decode().split("|")
        parts[5] = "11" * 32 + "\n"
        frames[0] = "|".join(parts).encode()
        got = self.feed_all(frames)
        self.assertEqual(got[0]["verdict"], "ERROR")

    def test_interrupted_request_is_error_not_silence(self):
        first = J.frames_for_submission(4, 4, 0, bytes(range(200)))[:2]
        second = J.frames_for_submission(5, 4, 0, b"ok\n")[:1]
        got = self.feed_all(first + second)
        self.assertEqual(got[0]["verdict"], "ERROR")
        self.assertEqual(got[0]["req"], 4)

    def test_fragment_without_request_is_refused(self):
        with self.assertRaises(J.FrameError):
            J.Session(self.lib).feed(J._line(["AS1", 9, 0, 1, "YWJj"]))


if __name__ == "__main__":
    unittest.main()
