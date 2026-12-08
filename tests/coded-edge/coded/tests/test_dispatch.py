"""Dispatch tests with a fake link: no hardware, but the same code path the
boards drive (filter -> decode -> bit-exact check).  L01/L02: every assertion
comes from a real run; a short answer must raise, never return a default."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import codec  # noqa: E402
import dispatch  # noqa: E402
import tasks  # noqa: E402


class FakeLink:
    def __init__(self, replies=()):
        self.port = "/dev/fake"
        self.mac = "02:00:00:00:00:05"
        self.queue = list(replies)
        self.sent = []

    def send(self, line):
        self.sent.append(line)
        return time.monotonic()

    def pump(self, until):
        out = [(time.monotonic(), r) for r in self.queue]
        self.queue = []
        return out


def reply(task_id, shard, vhex, status="ok", crc=None):
    return {"k": "r", "i": task_id, "r": shard, "s": status, "v": vhex,
            "c": crc if crc is not None else "%04x" % dispatch.crc16_ccitt(vhex.encode())}


def shard_answers(task, encoding, n, k):
    gen = codec.generator(encoding, n, k)
    shards = codec.encode_rows(task["blocks"], gen)
    return [tasks.hex4(codec.dot_rows(s, task["x"])) for s in shards]


class TestCodedMv(unittest.TestCase):
    def setUp(self):
        self.task = tasks.make_mv(77, 4, 2, 2)
        self.answers = shard_answers(self.task, "parity", 3, 2)

    def test_any_two_of_three_decodes_bit_exactly(self):
        # decoding maths only: T-12 made "exactly k" refusable, so say which
        # policy this test is about instead of riding on a default.
        for keep in [(0, 1), (0, 2), (1, 2)]:
            link = FakeLink([reply(1000 + s, s, self.answers[s]) for s in keep])
            res = dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3,
                                        gap=0, policy="accept_k")
            self.assertTrue(res["ok"], "shards %r" % (keep,))
            self.assertEqual(res["got"], self.task["want"])
            self.assertEqual(res["shards_used"], list(keep))
            self.assertEqual(len(link.sent), 3, "all n shards are sent, k are needed")

    def test_fewer_than_k_raises_and_says_how_many(self):
        link = FakeLink([reply(1000, 0, self.answers[0])])
        with self.assertRaises(dispatch.CannotReconstruct) as ctx:
            dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3, gap=0)
        self.assertIn("need", str(ctx.exception).replace("needed", "need"))
        self.assertEqual(ctx.exception.result["arrived"], 1)
        self.assertFalse(ctx.exception.result["ok"])

    def test_bad_checksum_is_not_an_answer(self):
        bad = reply(1000, 0, self.answers[0], crc="0000")
        while bad["c"] == "%04x" % dispatch.crc16_ccitt(self.answers[0].encode()):
            bad["c"] = "0001"
        link = FakeLink([bad, reply(1001, 1, self.answers[1])])
        with self.assertRaises(dispatch.CannotReconstruct) as ctx:
            dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3, gap=0)
        self.assertEqual(ctx.exception.result["arrived"], 1)
        self.assertEqual(ctx.exception.result["rejected"], 1)

    def test_error_reply_and_wrong_id_are_rejected(self):
        link = FakeLink([reply(9999, 0, self.answers[0]),
                         reply(1001, 1, self.answers[1], status="err", crc="0000")])
        with self.assertRaises(dispatch.CannotReconstruct) as ctx:
            dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3, gap=0)
        self.assertEqual(ctx.exception.result["arrived"], 0)
        # the error reply belongs to this run, the id-9999 one does not
        self.assertEqual(ctx.exception.result["rejected"], 1)
        self.assertEqual(ctx.exception.result["stale"], 1)

    def test_two_boards_answering_the_same_shard_are_copies_not_two_shards(self):
        link = FakeLink([reply(1000, 0, self.answers[0]), reply(1000, 0, self.answers[0]),
                         reply(1001, 1, self.answers[1])])
        res = dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3,
                                    gap=0, policy="accept_k")
        self.assertTrue(res["ok"])
        self.assertEqual(res["copies"], {"0": 2, "1": 1})
        self.assertEqual(res["physical_copies"], 3)
        self.assertEqual(res["arrived"], 2)

    def test_request_lines_respect_the_254_byte_cap(self):
        link = FakeLink([reply(1000, 0, self.answers[0]), reply(1001, 1, self.answers[1])])
        dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3, gap=0,
                              policy="accept_k")
        for line in link.sent:
            self.assertLessEqual(len(line.encode()), 254)
            json.loads(line)


class TestRecorder(unittest.TestCase):
    def test_every_reply_is_written_with_port_mac_and_time(self):
        task = tasks.make_mv(78, 4, 2, 2)
        answers = shard_answers(task, "parity", 3, 2)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "rec.jsonl")
            rec = dispatch.Recorder(path)
            link = FakeLink([reply(1000, 0, answers[0]), reply(1001, 1, answers[1])])
            dispatch.run_coded_mv(link, task, "parity", 3, 2, timeout=0.3, gap=0,
                                  recorder=rec, policy="accept_k")
            rec.close()
            with open(path, encoding="utf-8") as f:
                lines = [json.loads(x) for x in f]
        self.assertEqual(len(lines), 2)
        for ln in lines:
            for key in ("run", "tag", "shard", "task_id", "in", "v", "c", "via",
                        "sent_t", "recv_t", "dt_s", "port", "port_mac"):
                self.assertIn(key, ln)
            self.assertEqual(ln["port"], "/dev/fake")
            self.assertEqual(ln["tag"], "parity")
            self.assertIsInstance(json.loads(ln["in"]), dict)
            self.assertLessEqual(ln["sent_t"], ln["recv_t"])


    def test_wrong_shard_with_valid_crc_is_caught_not_decoded(self):
        task = tasks.make_mv(92, 4, 2, 2)
        answers = shard_answers(task, "parity", 3, 2)
        bad = answers[2][:-4] + "%04x" % ((int(answers[2][-4:], 16) + 1) % codec.P)
        link = FakeLink([reply(1000, 0, answers[0]), reply(1001, 1, answers[1]),
                         reply(1002, 2, bad)])
        with self.assertRaises(dispatch.CannotReconstruct) as ctx:
            dispatch.run_coded_mv(link, task, "parity", 3, 2, timeout=0.3,
                                  early_stop=3, gap=0)
        self.assertTrue(ctx.exception.result.get("corrupt"))
        self.assertIn("wrong", str(ctx.exception))

    def test_consistent_three_shards_are_cross_checked(self):
        task = tasks.make_mv(93, 4, 2, 2)
        answers = shard_answers(task, "parity", 3, 2)
        link = FakeLink([reply(1000 + s, s, answers[s]) for s in range(3)])
        res = dispatch.run_coded_mv(link, task, "parity", 3, 2, timeout=0.3,
                                    early_stop=3, gap=0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["crosschecks"], 3)


class TestStrictDefault(unittest.TestCase):
    """T-12 A: exactly k shards is a decode, not a verified answer.

    `ok` in these tests comes from comparing against the reference answer, which
    only the test has; the shipping path must not need it to decide whether the
    answer is trustworthy.  So the default refuses, and nothing hands back ok.
    """

    def setUp(self):
        self.task = tasks.make_mv(77, 4, 2, 2)
        self.answers = shard_answers(self.task, "parity", 3, 2)
        self.k_replies = [reply(1000, 0, self.answers[0]), reply(1001, 1, self.answers[1])]

    def test_default_refuses_exactly_k_and_returns_no_ok_answer(self):
        link = FakeLink(list(self.k_replies))
        with self.assertRaises(dispatch.Unverified) as ctx:
            dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3, gap=0)
        res = ctx.exception.result
        self.assertEqual(res["status"], "unverified")
        self.assertFalse(res["ok"])
        self.assertNotIn("got", res, "an unverified run must not carry an answer row")
        self.assertEqual(res["arrived"], 2)
        self.assertEqual(res["crosschecks"], 1)

    def test_accept_k_switch_keeps_the_old_behaviour(self):
        link = FakeLink(list(self.k_replies))
        res = dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3,
                                    gap=0, policy="accept_k")
        self.assertTrue(res["ok"])
        self.assertEqual(res["crosschecks"], 1)
        self.assertEqual(res["status"], "accepted_k")

    def test_k_plus_one_still_answers_under_the_default(self):
        link = FakeLink([reply(1000 + s, s, self.answers[s]) for s in range(3)])
        res = dispatch.run_coded_mv(link, self.task, "parity", 3, 2, timeout=0.3,
                                    early_stop=3, gap=0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["crosschecks"], 3)
        self.assertEqual(res["status"], "verified")

    def test_unknown_policy_is_refused(self):
        with self.assertRaises(ValueError):
            dispatch.run_coded_mv(FakeLink([]), self.task, "parity", 3, 2,
                                  timeout=0.3, gap=0, policy="yolo")


class TestParseReply(unittest.TestCase):
    def test_prefix_tells_mesh_from_local_and_junk_is_ignored(self):
        body = ("{\"k\":\"r\",\"i\":7,\"r\":1,\"s\":\"ok\","
                "\"v\":\"0001\",\"c\":\"0000\"}")
        self.assertEqual(dispatch.parse_reply("[mesh] " + body)["via"], "mesh")
        self.assertEqual(dispatch.parse_reply("[local] " + body)["via"], "local")
        boot = "I (1234) wifi: state: run -> init\n" + body
        self.assertEqual(dispatch.parse_reply(boot)["i"], 7)
        self.assertIsNone(dispatch.parse_reply("I (1) boot: no json here"))
        self.assertIsNone(dispatch.parse_reply('{"k":"x"}'))

    def test_crc16_matches_the_protocol_vector(self):
        self.assertEqual(dispatch.crc16_ccitt(b"57cd9a2c033600fd"), 0x97A0)


class TestDirectAndRepeat(unittest.TestCase):
    def test_direct_needs_all_k_blocks(self):
        task = tasks.make_mv(90, 4, 2, 2)
        answers = shard_answers(task, "parity", 3, 2)
        ok_link = FakeLink([reply(3000 + s, s, answers[s]) for s in range(2)])
        res = dispatch.run_direct_mv(ok_link, task, timeout=0.3, gap=0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["got"], task["want"])
        one = FakeLink([reply(3000, 0, answers[0])])
        with self.assertRaises(dispatch.CannotReconstruct):
            dispatch.run_direct_mv(one, task, timeout=0.3, gap=0)

    def test_crc_repetition_one_copy_is_enough_but_disagreement_is_not_voted_on(self):
        task = tasks.make_crc(5, 12)
        vhex = task["want"]
        one = FakeLink([reply(5000, 0, vhex)])
        res = dispatch.run_crc_repetition(one, task, n=3, timeout=0.3, gap=0)
        self.assertTrue(res["ok"])
        self.assertEqual(res["got"], task["want"])
        bad = "%s%s" % (vhex[:-1], "%x" % (int(vhex[-1], 16) ^ 1))
        two = FakeLink([reply(5000, 0, vhex), reply(5001, 1, bad)])
        with self.assertRaises(codec.CopyMismatch):
            dispatch.run_crc_repetition(two, task, n=3, timeout=0.3, gap=0)

    def test_missing_shard_in_coded_path_costs_nothing_when_k_arrived(self):
        task = tasks.make_mv(91, 4, 2, 2)
        answers = shard_answers(task, "parity", 3, 2)
        link = FakeLink([reply(1000, 0, answers[0]), reply(1001, 1, answers[1])])
        t0 = time.monotonic()
        res = dispatch.run_coded_mv(link, task, "parity", 3, 2, timeout=5.0, gap=0,
                                    policy="accept_k")
        self.assertTrue(res["ok"])
        self.assertLess(time.monotonic() - t0, 2.0, "must not wait for shard 2")


if __name__ == "__main__":
    unittest.main()

