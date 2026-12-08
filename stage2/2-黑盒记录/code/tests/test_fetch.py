"""The read-back path has to end with either every record or a named hole.

A dump is a stream of ``BBD|seq|i|n|b64`` lines, every one of them a lossy
broadcast.  S2-03 lost so many that only the last ten records could be checked,
so the product of this file is: *the same bytes*, or *these seqs are missing*.
Never "probably fine".

The simulator answers like B does (``BBQ|from|n`` -> fragments + ``BBX``) and
drops a configurable fraction of the fragments, so a test can be run at the
30 % loss the ticket asks for without a radio.
"""
import base64
import os
import random
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bb_fetch as F      # noqa: E402
import bb_model as M      # noqa: E402
import bb_verify as V     # noqa: E402


def make_card(n, boot=1):
    """A chain of n line records, the way the board builds them."""
    out = b""
    prev = bytes(32)
    for i in range(n):
        rec = M.build_record(i, 1000 + i, boot, 5_000_000 + i,
                             M.SRC_HEARTBEAT, M.KIND_LINE,
                             b"heartbeat line %05d" % i, prev)
        prev = rec[M.O_HASH:M.O_HASH + 32]
        out += rec
    return out


class SimLink:
    """B + coordinator + radio, minus the radio.

    ``drop`` is the probability that one BBD line never arrives: the S2-03
    measurement was bad enough that whole records went missing, which is the
    same thing one fragment at a time.
    """

    def __init__(self, card, drop=0.30, seed=1):
        self.recs, _ = M.parse_records(card)
        self.drop = drop
        self.rng = random.Random(seed)
        self.outbox = []
        self.writes = []          # (monotonic time, request line)
        self.lost = 0
        self.served = 0

    def write(self, data):
        text = data.decode("ascii").strip()
        self.writes.append((time.monotonic(), text))
        if not text.startswith("BBQ|"):
            return
        frm, n = (int(x) for x in text.split("|")[1:3])
        if n == 0:
            self.outbox.append("BBS|%d|0|0" % len(self.recs))
            return
        sent = 0
        for r in self.recs[frm:frm + n]:
            sent += 1
            raw = r["raw"]
            nfrag = (len(raw) + F.CHUNK - 1) // F.CHUNK
            for i in range(nfrag):
                blob = raw[i * F.CHUNK:(i + 1) * F.CHUNK]
                if self.rng.random() < self.drop:
                    self.lost += 1
                    continue
                self.served += 1
                self.outbox.append("BBD|%d|%d|%d|%s"
                                   % (r["seq"], i, nfrag,
                                      base64.b64encode(blob).decode("ascii")))
        self.outbox.append("BBX|%d|%d" % (frm, sent))

    def read_lines(self):
        out, self.outbox = self.outbox, []
        return out


def joined(res, frm, n):
    return b"".join(res["records"][s] for s in range(frm, frm + n)
                    if s in res["records"])



class TestFetch(unittest.TestCase):
    def test_complete_through_30pct_loss(self):
        card = make_card(40)
        link = SimLink(card, drop=0.30, seed=7)
        res = F.fetch(link, 0, 40, gap=0.0, quiet=True)
        self.assertEqual(res["missing"], [])
        self.assertEqual(joined(res, 0, 40), card)
        # The first pass is expected to be lossy; the point is that the holes
        # were asked for again rather than quietly dropped.
        self.assertGreater(res["stats"]["first_pass_missing"], 0)
        self.assertGreater(res["stats"]["recovered"], 0)

    def test_without_repair_the_range_is_incomplete(self):
        """The check that keeps the test above honest: no repair, no promises."""
        card = make_card(40)
        link = SimLink(card, drop=0.30, seed=7)
        res = F.fetch(link, 0, 40, tries=0, gap=0.0, quiet=True)
        self.assertGreater(len(res["missing"]), 0)
        # What did arrive must still be right; "incomplete" is not "corrupt".
        for s, raw in res["records"].items():
            self.assertIsNone(F.check_record(s, raw))

    def test_a_corrupt_record_is_reported_not_used(self):
        card = bytearray(make_card(20))
        recs, _ = M.parse_records(bytes(card))
        off = recs[10]["off"] + M.HEADER_LEN          # first payload byte
        card[off] ^= 0x01
        link = SimLink(bytes(card), drop=0.0, seed=3)
        res = F.fetch(link, 0, 20, gap=0.0, quiet=True)
        self.assertEqual(res["missing"], [10])
        self.assertNotIn(10, res["records"])
        self.assertIn("mismatch", res["reasons"][10])
        self.assertEqual(len(res["records"]), 19)

    def test_reading_is_idempotent(self):
        card = make_card(12)
        first = F.fetch(SimLink(card, drop=0.0, seed=2), 4, 3, gap=0.0,
                        quiet=True)
        second = F.fetch(SimLink(card, drop=0.0, seed=9), 4, 3, gap=0.0,
                         quiet=True)
        self.assertEqual(joined(first, 4, 3), joined(second, 4, 3))
        recs, _ = M.parse_records(card)
        self.assertEqual(joined(first, 4, 3),
                         b"".join(r["raw"] for r in recs[4:7]))

    def test_past_the_end_is_named_not_invented(self):
        card = make_card(5)
        res = F.fetch(SimLink(card, drop=0.0, seed=1), 5, 3, gap=0.0,
                      quiet=True)
        self.assertEqual(res["missing"], [5, 6, 7])
        self.assertEqual(res["records"], {})

    def test_requests_keep_the_eight_per_second_budget(self):
        """The coordinator forwards 8 frames/s; a client that asks faster gets
        E_BUSY and teaches nobody anything, so the pacing is part of the tool."""
        card = make_card(40)
        link = SimLink(card, drop=0.30, seed=5)
        F.fetch(link, 0, 40, tries=2, gap=0.05, quiet=True)
        self.assertGreater(len(link.writes), 3)
        gaps = [b[0] - a[0] for a, b in zip(link.writes, link.writes[1:])]
        self.assertGreaterEqual(min(gaps), 0.04)

    def test_grouping_sends_runs_not_one_two_three(self):
        self.assertEqual(F.runs([1, 2, 3, 5, 7, 8], 32),
                         [(1, 3), (5, 5), (7, 8)])
        self.assertEqual(F.runs([1, 2, 3, 4, 5], 2), [(1, 2), (3, 4), (5, 5)])

    def test_crlf_lines_are_accepted(self):
        """The coordinator's console is in text mode: lines arrive as CRLF.

        S2-06 lost an entire full-card dump to this: strict base64 refuses the
        trailing '\\r', so every fragment was parsed as garbage and the run
        reported 0 of 4876 records while the board was sending them correctly.
        """
        raw = M.build_record(0, 1000, 1, 5_000_000, M.SRC_HEARTBEAT,
                             M.KIND_LINE, b"crlf", bytes(32))
        line = "BBD|0|0|1|%s\r" % base64.b64encode(raw).decode("ascii")
        asm = F.Assembler()
        self.assertTrue(asm.feed(line))
        self.assertEqual(asm.raw(0)[0], raw)

    def test_dump_file_with_crlf_reads_back(self):
        card = make_card(4)
        res = F.fetch(SimLink(card, drop=0.0, seed=1), 0, 4, gap=0.0,
                      quiet=True)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "crlf.dump")
            F.emit_dump(path, res["records"])
            with open(path, "r", encoding="ascii") as f:
                text = f.read()
            with open(path, "w", encoding="ascii") as f:
                f.write(text.replace("\n", "\r\n"))
            self.assertEqual(V.load_dump(path), card)

    def test_dump_file_is_canonical_and_verifiable(self):
        card = make_card(30)
        res = F.fetch(SimLink(card, drop=0.30, seed=11), 0, 30, gap=0.0,
                      quiet=True)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "card.dump")
            F.emit_dump(path, res["records"])
            self.assertEqual(V.load_dump(path), card)
            self.assertTrue(V.verify(V.load_dump(path))["ok"])


if __name__ == "__main__":
    unittest.main()
