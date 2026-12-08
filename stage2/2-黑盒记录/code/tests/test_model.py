"""The model must reproduce the wire contract, including the ugly cases."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bb_model as M  # noqa: E402


def send(board, at, payload, msg_id, src=M.SRC_HEARTBEAT, t_host=1234,
         kind=M.KIND_LINE):
    frames = M.frames_for_payload(msg_id, t_host, src, kind, payload)
    for f in frames:
        board.frame(at, f)
    return frames


class Records(unittest.TestCase):
    def test_one_line_is_one_record(self):
        b = M.Board()
        line = b"[2026-11-29 01:30][Atlas][x][\xe5\xbc\x80\xe5\xa7\x8b]"
        frames = send(b, 5000, line, 1)
        self.assertEqual(len(frames), 1)
        r = b.records()[0]
        self.assertEqual((r["seq"], r["t_board_ms"], r["t_host_ms"]), (0, 5000, 1234))
        self.assertEqual((r["src"], r["kind"]), (M.SRC_HEARTBEAT, M.KIND_LINE))
        self.assertEqual(r["payload"], line)
        self.assertEqual(r["payload_len"], len(line))

    def test_fragmentation_reassembles_exactly(self):
        payload = bytes(range(200)) + b"tail"       # 204 B -> 2 fragments
        b = M.Board()
        frames = send(b, 100, payload, 2)
        self.assertEqual(len(frames), 2)
        recs = b.records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["payload"], payload)

    def test_out_of_order_fragments_still_reassemble(self):
        payload = bytes(range(200)) + b"tail"
        b = M.Board()
        frames = M.frames_for_payload(3, 9, M.SRC_MINITASK, M.KIND_LINE, payload)
        b.frame(50, frames[1])
        b.frame(60, frames[0])
        recs = b.records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["payload"], payload)
        # the record is stamped when it completed, not when it started
        self.assertEqual(recs[0]["t_board_ms"], 60)

    def test_empty_payload(self):
        b = M.Board()
        frames = send(b, 10, b"", 4)
        self.assertEqual(len(frames), 1)
        r = b.records()[0]
        self.assertEqual(r["payload_len"], 0)
        self.assertEqual(r["payload"], b"")

    def test_non_utf8_payload_is_bytes(self):
        payload = b"\x80\xff\x00abc\xfe"
        b = M.Board()
        send(b, 10, payload, 5)
        self.assertEqual(b.records()[0]["payload"], payload)

    def test_missing_fragment_becomes_frag_lost(self):
        b = M.Board()
        frames = M.frames_for_payload(10, 77, M.SRC_HEARTBEAT, M.KIND_LINE,
                                      bytes(range(200)) + b"xyz")
        b.frame(100, frames[0])                    # 1 of 2 only
        send(b, 200, b"next", 11)                  # a new message arrives
        recs = b.records()
        self.assertEqual(len(recs), 2)
        self.assertEqual((recs[0]["src"], recs[0]["kind"]),
                         (M.SRC_SYS, M.KIND_FRAG_LOST))
        self.assertEqual(recs[0]["payload"], b"lost:10:1/2")
        self.assertEqual(recs[0]["t_host_ms"], 77)
        self.assertEqual(recs[1]["payload"], b"next")

    def test_unfinished_message_is_flushed_at_the_end(self):
        b = M.Board()
        frames = M.frames_for_payload(12, 1, 0, 0, bytes(range(200)) + b"zz")
        b.frame(10, frames[0])
        b.finish(99)
        r = b.records()[0]
        self.assertEqual((r["kind"], r["t_board_ms"]), (M.KIND_FRAG_LOST, 99))
        self.assertEqual(r["payload"], b"lost:12:1/2")

    def test_boot_counter_is_recorded_and_carried(self):
        b = M.Board()
        b.boot_event(0, 7)
        send(b, 10, b"after reboot", 20)
        recs = b.records()
        self.assertEqual((recs[0]["src"], recs[0]["kind"]), (M.SRC_SYS, M.KIND_BOOT))
        self.assertEqual(recs[0]["boot_count"], 7)
        self.assertEqual(recs[1]["boot_count"], 7)
        self.assertEqual(recs[1]["seq"], 1)

    def test_chain_is_continuous(self):
        b = M.Board()
        for i in range(5):
            send(b, 10 * i, b"line %d" % i, 100 + i)
        recs = b.records()
        prev = bytes(32)
        for r in recs:
            self.assertEqual(r["prev_hash"], prev)
            prev = r["rec_hash"]
        self.assertEqual(b.chain, prev)


class TaskSource(unittest.TestCase):
    """S2-10: the double-run result is source 5, and the verifier must name it.

    The board refused src=5 outright (`bb_build_record`: src > 4 -> -1), so
    every MTF came back as `MTFR|...|-` and the chain grew by zero.  A source
    the model cannot name is the same defect on the Mac side: bb_verify would
    report an unknown source instead of `task`.
    """

    def test_task_source_builds_and_reads_back(self):
        self.assertEqual(M.SRC_TASK, 5)
        self.assertEqual(M.SRC_NAMES[M.SRC_TASK], "task")
        payload = b"1|0|PASS|PASS|PASS|" + b"a" * 64 + b"|" + b"b" * 16
        rec = M.build_record(0, 10, 0, 0, M.SRC_TASK, M.KIND_LINE, payload,
                             bytes(32))
        got, why = M.parse_records(rec)
        self.assertFalse(why)
        self.assertEqual(got[0]["src"], M.SRC_TASK)
        self.assertEqual(got[0]["payload"], payload)

    def test_nothing_above_task_is_known(self):
        with self.assertRaises(ValueError):
            M.build_record(0, 1, 0, 0, 6, M.KIND_LINE, b"", bytes(32))



class Wire(unittest.TestCase):
    def test_frames_are_at_most_240_bytes(self):
        for n in (0, 1, 127, 128, 129, 300, 4096):
            for f in M.frames_for_payload(1, 0, 0, 0, b"x" * n):
                self.assertLessEqual(len(f), M.MAX_LINE)

    def test_frame_roundtrip(self):
        f = M.encode_frame(9, 1700000000123, M.SRC_MINIREPLY, M.KIND_LINE, 1, 2,
                           b"\x00\xffhi")
        d = M.parse_frame(f)
        self.assertEqual((d["msg_id"], d["t_host_ms"], d["src"], d["kind"],
                          d["frag_i"], d["frag_n"], d["chunk"]),
                         (9, 1700000000123, M.SRC_MINIREPLY, M.KIND_LINE, 1, 2,
                          b"\x00\xffhi"))

    def test_parser_rejects_what_it_should(self):
        cases = [
            b"BB1|1|2|0|0|0|1|eA==",        # no LF
            b"BB2|1|2|0|0|0|1|eA==\n",      # bad magic
            b"BB1|1|2|0|0|0|eA==\n",        # 7 fields
            b"BB1|1|2|0|0|0|1|eA==|x\n",    # 9 fields
            b"BB1|1|2|0|0|0|1|***\n",       # bad base64
            b"BB1|1|2|9|0|0|1|eA==\n",      # bad source
            b"BB1|1|2|0|9|0|1|eA==\n",      # bad kind
            b"BB1|1|2|0|0|1|1|eA==\n",      # frag_i >= frag_n
            b"BB1|1|2|0|0|0|0|eA==\n",      # frag_n == 0
            b"BB1|0|2|0|0|0|1|eA==\n",      # msg_id 0
            b"BB1|1|2|0|0|-1|1|eA==\n",     # negative index
            b"BB1|x|2|0|0|0|1|eA==\n",      # non-numeric field
            b"BB1|1|2|0|0|0|1|" + b"A" * 240 + b"\n",   # over the line limit
        ]
        for line in cases:
            with self.assertRaises(M.FrameError, msg=line):
                M.parse_frame(line)


    def test_oversize_chunk_is_refused(self):
        with self.assertRaises(M.FrameError):
            M.encode_frame(1, 2, 0, 0, 0, 1, b"y" * (M.CHUNK + 1))


if __name__ == "__main__":
    unittest.main()
