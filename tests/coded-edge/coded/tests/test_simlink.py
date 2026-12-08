"""T-04 SimLink: a simulated coordinator+mesh link, no serial port, no boards.

Every test here drives SimLink the way `dispatch` does (send a request line,
pump for replies) and compares against the protocol in 测试/协议.md - the same
semantics the firmware was verified against in T-02.  Nothing reads source text
(L01) and a missing reply is recorded as missing, never as a zero (L02).
"""
import json
import os
import statistics
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import codec  # noqa: E402
import dispatch  # noqa: E402
import simlink  # noqa: E402
import tasks  # noqa: E402


def truth_hex(task, block=0):
    return "".join("%04x" % v for v in codec.dot_rows(task["blocks"][block], task["x"]))


class TestBoardReply(unittest.TestCase):
    """The pure request -> reply function both SimLink and its tests use."""

    def test_mv_answer_is_the_board_answer(self):
        task = tasks.make_mv(9, 4, 2, 3)
        req = tasks.mv_request(7, 1, task["blocks"][1], task["x"])
        rep = simlink.board_reply(req)
        self.assertEqual(rep["k"], "r")
        self.assertEqual(rep["i"], 7)
        self.assertEqual(rep["r"], 1)
        self.assertEqual(rep["s"], "ok")
        want = truth_hex(task, 1)
        self.assertEqual(rep["v"], want)
        self.assertEqual(rep["c"], "%04x" % dispatch.crc16_ccitt(want.encode()))

    def test_unknown_op_is_cap_missing(self):
        rep = simlink.board_reply('{"t":"cc","i":1,"o":"fft","r":0,"v":"00"}')
        self.assertEqual(rep["s"], "err")
        self.assertEqual(rep["e"]["c"], "E_CAP_MISSING")

    def test_bad_width_is_bad_arg(self):
        rep = simlink.board_reply('{"t":"cc","i":1,"o":"mv","r":0,"w":2,"n":2,'
                                  '"M":"00010002","v":"0005000700"}')
        self.assertEqual(rep["s"], "err")
        self.assertEqual(rep["e"]["c"], "E_BAD_ARG")

    def test_missing_task_id_is_bad_arg(self):
        rep = simlink.board_reply('{"t":"cc","o":"crc","r":0,"v":"00"}')
        self.assertEqual(rep["s"], "err")
        self.assertEqual(rep["e"]["c"], "E_BAD_ARG")

    def test_255_bytes_is_rejected_whole_and_not_executed(self):
        task = tasks.make_mv(3, 4, 2, 12)          # 12 rows -> 268 B line
        line = tasks.mv_request(611, 0, task["blocks"][0], task["x"])
        self.assertGreater(len(line.encode()), simlink.LINE_MAX)
        rep = simlink.board_reply(line)
        self.assertEqual(rep["kind"], "result")
        self.assertEqual(rep["error"]["code"], "E_TOO_LONG")
        self.assertEqual(rep["limit"], simlink.LINE_MAX)
        self.assertNotIn("k", rep, "a refused line must not carry an answer")
        self.assertNotIn("v", rep)

    def test_240_bytes_still_runs(self):
        w = tasks.max_block_rows(4)
        self.assertEqual(tasks.line_bytes(w, 4), 240)      # worst-case id/shard
        task = tasks.make_mv(4, 4, 2, w)
        line = tasks.mv_request(610, 0, task["blocks"][0], task["x"])
        self.assertLessEqual(len(line.encode()), simlink.LINE_MAX)
        self.assertGreater(len(line.encode()), 128, "above the old 128 B limit")
        self.assertEqual(simlink.board_reply(line)["s"], "ok")


class TestProfiles(unittest.TestCase):
    def test_ideal_lands_everything_immediately(self):
        clock = simlink.Clock()
        link = simlink.SimLink(simlink.IDEAL, seed=1, clock=clock)
        task = tasks.make_mv(2, 4, 2, 3)
        t0 = clock.monotonic()
        link.send(tasks.mv_request(10, 0, task["blocks"][0], task["x"]))
        got = link.pump(t0 + 1.0)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0] - t0, 0.0)

    def test_measured_window_rate_is_seven_of_thirty(self):
        """T-12 C: the 6 s window is the honest denominator - 7 paired, not 11."""
        clock = simlink.Clock()
        link = simlink.SimLink(simlink.MEASURED, seed=20261128, clock=clock)
        task = tasks.make_mv(5, 4, 2, 3)
        sent = 3000
        for i in range(sent):
            link.send(tasks.mv_request(1000 + i, 0, task["blocks"][0], task["x"]))
        got = link.pump(clock.monotonic() + 7.0)
        ratio = len(got) / float(sent)
        self.assertGreater(ratio, 0.19)
        self.assertLess(ratio, 0.28)
        self.assertEqual(len(got), link.n_landed)
        late_ratio = link.n_late / float(sent)
        self.assertGreater(late_ratio, 0.10)
        self.assertLess(late_ratio, 0.17)

    def test_measured_delays_reproduce_min_median_max(self):
        """The 7 paired dt values, and only those, shape a landing delay.

        A late reply has no recorded arrival time (all T-10 says is "after the
        window"), so it carries `due_s = None` and is left out here instead of
        being given an invented delay.
        """
        clock = simlink.Clock()
        link = simlink.SimLink(simlink.MEASURED, seed=7, clock=clock)
        task = tasks.make_mv(6, 4, 2, 3)
        due = []
        for i in range(700):
            t = link.send(tasks.mv_request(2000 + i, 0, task["blocks"][0], task["x"]))
            fate = link.fates[-1]
            if fate["due_s"] is not None:
                due.append(fate["due_s"] - t)
        self.assertEqual(round(min(due), 3), round(min(simlink.MEASURED["delays_s"]), 3))
        self.assertEqual(round(statistics.median(due), 3), 1.065)
        self.assertEqual(round(max(due), 3), 4.969)

    def test_same_seed_same_fate(self):
        task = tasks.make_mv(8, 4, 2, 3)
        lines = [tasks.mv_request(3000 + i, 0, task["blocks"][0], task["x"]) for i in range(40)]
        patterns = []
        for _ in range(2):
            clock = simlink.Clock()
            link = simlink.SimLink(simlink.MEASURED, seed=99, clock=clock)
            for line in lines:
                link.send(line)
            link.pump(clock.monotonic() + 30.0)
            patterns.append([v["landed"] for v in link.schedule.values()])
        self.assertEqual(patterns[0], patterns[1])


class TestMeasuredWindow(unittest.TestCase):
    """T-12 C: the 4 late replies are a class of their own, not free extra landings.

    The 6 s window is what a run actually waits for, so the useful rate is 7/30;
    the other 4 arrived only after the window and are counted apart.
    """

    def test_fields_add_up_to_the_thirty_singles(self):
        m = simlink.MEASURED
        self.assertEqual(m["land_landed"], 7)
        self.assertEqual(m["land_sent"], 30)
        self.assertEqual(m["late_count"], 4)
        self.assertAlmostEqual(m["land_rate"], 7.0 / 30.0, places=12)
        self.assertAlmostEqual(m["late_rate"], 4.0 / 30.0, places=12)
        self.assertEqual(m["land_landed"] + m["late_count"], 11)

    def test_note_and_source_quote_the_same_numbers(self):
        m = simlink.MEASURED
        self.assertIn("%d of %d" % (m["land_landed"], m["land_sent"]), m["note"])
        self.assertIn("%d" % m["late_count"], m["note"])
        self.assertIn("T-10-after-patient.json", m["source"])

    def test_a_late_reply_is_not_delivered_inside_the_window(self):
        clock = simlink.Clock()
        link = simlink.SimLink(simlink.MEASURED, seed=4, clock=clock)
        task = tasks.make_mv(9, 4, 2, 3)
        t0 = clock.monotonic()
        for i in range(600):
            link.send(tasks.mv_request(4000 + i, 0, task["blocks"][0], task["x"]))
        got = link.pump(t0 + 6.0)                 # a run's timeout, as in T-10
        self.assertTrue(link.n_late > 0, "this seed must produce some late replies")
        self.assertEqual(len(got), link.n_landed)
        late_flag = [v for v in link.fates if v["late"]]
        self.assertEqual(len(late_flag), link.n_late)
        self.assertEqual(len(link.fates), 600)
        for v in late_flag:
            self.assertFalse(v["landed"])
            self.assertIsNone(v["due_s"])


class TestInjections(unittest.TestCase):
    """f/d/y must mean exactly what 协议.md says, because T-04's matrix and the
    T-02 board logs are read side by side."""

    def _one(self, inject, profile=None):
        clock = simlink.Clock()
        link = simlink.SimLink(profile or simlink.IDEAL, seed=3, clock=clock)
        task = tasks.make_mv(11, 4, 2, 3)
        t = link.send(tasks.mv_request(50, 0, task["blocks"][0], task["x"],
                                       inject=inject))
        return link, t, clock, task

    def test_f1_flips_the_value_but_keeps_the_old_checksum(self):
        link, t, clock, task = self._one({"f": 1})
        got = link.pump(t + 1.0)
        self.assertEqual(len(got), 1)
        rep = got[0][1]
        truth = truth_hex(task)
        self.assertEqual(rep["v"][:-1], truth[:-1])
        self.assertNotEqual(rep["v"], truth)
        self.assertEqual(rep["c"], "%04x" % dispatch.crc16_ccitt(truth.encode()),
                         "f=1 leaves the checksum on the pre-flip value")
        self.assertNotEqual(rep["c"], "%04x" % dispatch.crc16_ccitt(rep["v"].encode()))

    def test_f2_recomputes_the_checksum(self):
        link, t, clock, task = self._one({"f": 2})
        rep = link.pump(t + 1.0)[0][1]
        self.assertEqual(rep["c"], "%04x" % dispatch.crc16_ccitt(rep["v"].encode()))

    def test_d1_is_total_silence(self):
        link, t, clock, task = self._one({"d": 1})
        self.assertEqual(link.pump(t + 10.0), [])
        self.assertEqual(link.schedule[0]["injected"], {"d": 1})

    def test_y_delays_the_reply(self):
        link, t, clock, task = self._one({"y": 1500})
        self.assertEqual(link.pump(t + 1.0), [])
        got = link.pump(t + 2.0)
        self.assertEqual(len(got), 1)
        self.assertAlmostEqual(got[0][0] - t, 1.5, places=6)


class TestLinkInterface(unittest.TestCase):
    def test_refuses_to_send_an_over_long_line_like_the_real_link(self):
        clock = simlink.Clock()
        link = simlink.SimLink(simlink.IDEAL, seed=1, clock=clock)
        task = tasks.make_mv(3, 4, 2, 12)
        line = tasks.mv_request(612, 0, task["blocks"][0], task["x"])
        with self.assertRaises(ValueError):
            link.send(line)
        self.assertEqual(link.sent, [], "nothing may reach the wire")
        self.assertEqual(link.pump(clock.monotonic() + 1.0), [])

    def test_has_the_same_attributes_dispatch_uses(self):
        link = simlink.SimLink(simlink.IDEAL, seed=1)
        for name in ("send", "pump", "close", "port", "mac"):
            self.assertTrue(hasattr(link, name), name)
        link.close()

    def test_collect_rejects_an_f1_reply_as_a_crc_mismatch(self):
        """The checksum path, not the simulator, is what discards f=1."""
        prev = dispatch.time
        clock = simlink.Clock()
        dispatch.time = simlink.TimeModule(clock)
        try:
            link = simlink.SimLink(simlink.IDEAL, seed=4, clock=clock)
            task = tasks.make_mv(13, 4, 2, 3)
            t0 = clock.monotonic()
            link.send(tasks.mv_request(60, 0, task["blocks"][0], task["x"],
                                       inject={"f": 1}))
            col = dispatch.collect(link, {0: 60}, 3, t0, 5.0, 1)
        finally:
            dispatch.time = prev
        self.assertEqual(col["got"], {})
        self.assertEqual(col["rejected"][0]["why"], "crc16 mismatch")


if __name__ == "__main__":
    unittest.main()

