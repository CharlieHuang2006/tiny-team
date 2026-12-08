"""Task/shape tests: fixed seeds, the line budget, and the offline round trip
that mirrors what the boards will do (L01: the check is a real encode ->
shard-results -> decode run, not a look at the source)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import codec  # noqa: E402
import tasks  # noqa: E402


class TestMvTask(unittest.TestCase):
    def test_same_seed_is_the_same_task(self):
        a = tasks.make_mv(7, 4, 2, 3)
        b = tasks.make_mv(7, 4, 2, 3)
        self.assertEqual(a["blocks"], b["blocks"])
        self.assertEqual(a["want"], b["want"])

    def test_different_seed_is_a_different_task(self):
        a = tasks.make_mv(7, 4, 2, 3)
        b = tasks.make_mv(8, 4, 2, 3)
        self.assertNotEqual(a["blocks"], b["blocks"])

    def test_shape_and_reference(self):
        t = tasks.make_mv(9, 4, 3, 2)
        self.assertEqual(len(t["blocks"]), 3)
        self.assertTrue(all(len(blk) == 2 and len(blk[0]) == 4 for blk in t["blocks"]))
        flat = [row for block in t["blocks"] for row in block]
        self.assertEqual(t["want"], codec.dot_rows(flat, t["x"]))
        self.assertEqual(len(t["want"]), 6)


class TestRequestShape(unittest.TestCase):
    def test_mv_request_is_json_the_coordinator_understands(self):
        req = tasks.mv_request(1234, 2, [[1, 2], [3, 4]], [5, 6])
        obj = json.loads(req)
        self.assertEqual(obj["t"], "cc")
        self.assertEqual(obj["i"], 1234)
        self.assertEqual(obj["o"], "mv")
        self.assertEqual(obj["r"], 2)
        self.assertEqual(obj["w"], 2)
        self.assertEqual(obj["n"], 2)
        self.assertEqual(obj["M"], "0001000200030004")
        self.assertEqual(obj["v"], "00050006")
        self.assertNotIn("to", obj)

    def test_local_variant_targets_the_coordinator_worker(self):
        obj = json.loads(tasks.mv_request(1, 0, [[1]], [1], to_local=True))
        self.assertEqual(obj["to"], "coordinator")

    def test_crc_request_shape(self):
        obj = json.loads(tasks.crc_request(77, 2, bytes.fromhex("00ff10")))
        self.assertEqual((obj["o"], obj["i"], obj["r"], obj["v"]), ("crc", 77, 2, "00ff10"))

    def test_largest_cell_is_still_four_hex_digits(self):
        self.assertEqual(tasks.hex4([codec.P - 1, 0, 255]), "fff0000000ff")
        self.assertEqual(len(tasks.hex4([codec.P - 1])), 4)


class TestLineBudget(unittest.TestCase):
    def test_max_rows_fits_and_one_more_does_not(self):
        for vec_len in (1, 2, 4, 8, 12, 16):
            w = tasks.max_block_rows(vec_len)
            self.assertGreaterEqual(w, 1, "vec_len=%d allows no shard at all" % vec_len)
            self.assertLessEqual(w * vec_len, tasks.MAX_CELLS)
            self.assertLessEqual(tasks.line_bytes(w, vec_len), tasks.LINE_MAX)
            if w < tasks.MAX_CELLS and (w + 1) * vec_len <= tasks.MAX_CELLS:
                self.assertGreater(tasks.line_bytes(w + 1, vec_len), tasks.LINE_MAX,
                                   "vec_len=%d: %d rows would still fit, budget not tight"
                                   % (vec_len, w + 1))

    def test_vector_too_long_for_even_one_row_reports_zero(self):
        for vec_len in (32, 64):
            self.assertEqual(tasks.max_block_rows(vec_len), 0)
            self.assertGreater(tasks.line_bytes(1, vec_len), tasks.LINE_MAX)

    def test_line_bytes_matches_the_formula(self):
        for vec_len in (2, 4, 8):
            base = tasks.line_bytes(1, vec_len) - 4 * vec_len - 4 * vec_len
            for w in (1, 2, 5):
                self.assertEqual(tasks.line_bytes(w, vec_len),
                                 base + 4 * w * vec_len + 4 * vec_len)


class TestOfflineRoundTrip(unittest.TestCase):
    def test_parity_task_any_two_shards_match_the_mac_reference(self):
        t = tasks.make_mv(20261128, 4, 2, 3)
        gen = codec.generator("parity", 3, 2)
        shards = codec.encode_rows(t["blocks"], gen)
        shard_results = [codec.dot_rows(s, t["x"]) for s in shards]
        for idxs in [(0, 1), (0, 2), (1, 2)]:
            got = codec.decode_results(gen, [(i, shard_results[i]) for i in idxs], 2, 3)
            self.assertTrue(tasks.check_mv(got, t)["ok"], "shards %r" % (idxs,))

    def test_mds_task_any_k_shards_match_the_mac_reference(self):
        t = tasks.make_mv(4242, 4, 2, 2)
        gen = codec.generator("vandermonde", 4, 2)
        shards = codec.encode_rows(t["blocks"], gen)
        shard_results = [codec.dot_rows(s, t["x"]) for s in shards]
        for idxs in [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]:
            got = codec.decode_results(gen, [(i, shard_results[i]) for i in idxs], 2, 2)
            self.assertTrue(tasks.check_mv(got, t)["ok"], "shards %r" % (idxs,))

    def test_wrong_answer_is_reported_with_the_first_difference(self):
        t = tasks.make_mv(11, 2, 2, 1)
        bad = [[[(v + 1) % codec.P for v in row] for row in blk] for blk in t["blocks"]]
        res = tasks.check_mv([codec.dot_rows(b, t["x"]) for b in bad], t)
        self.assertFalse(res["ok"])
        self.assertEqual(res["first_diff"], 0)


class TestCrc(unittest.TestCase):
    def test_reference_matches_the_well_known_vector(self):
        self.assertEqual(tasks.crc32_ieee(b"123456789"), 0xCBF43926)

    def test_three_copies_all_carry_the_same_answer(self):
        t = tasks.make_crc(5, 12)
        reqs = [tasks.crc_request(900 + i, i, t["payload"]) for i in range(3)]
        self.assertEqual(len({tasks.crc_request(900 + i, i, t["payload"]) for i in range(3)}), 3)
        self.assertEqual("%08x" % tasks.crc32_ieee(t["payload"]), t["want"])
        self.assertEqual(codec.repetition_decode([t["want"]]), t["want"])
        self.assertEqual(len(reqs[0]) <= tasks.LINE_MAX, True)


if __name__ == "__main__":
    unittest.main()
