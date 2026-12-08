"""Behaviour tests for the coded-computation codec (offline, no hardware).

Written before coded/codec.py existed: the first run fails on the missing
module, then the implementation makes them green.  Every test drives a real
encode -> decode round trip and compares bit-exactly; none of them looks at the
source text (L01).
"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import codec  # noqa: E402


def random_shards(seed, k, w, cols, gen):
    """A task split into k blocks, encoded into n shards, and the exact
    results each shard should produce on the board."""
    rnd = random.Random(seed)
    blocks = [[[rnd.randrange(codec.P) for _ in range(cols)] for _ in range(w)]
              for _ in range(k)]
    vec = [rnd.randrange(codec.P) for _ in range(cols)]
    shards = codec.encode_rows(blocks, gen)
    shard_results = [codec.dot_rows(s, vec) for s in shards]
    block_results = [codec.dot_rows(b, vec) for b in blocks]
    return shards, shard_results, block_results


class TestGenerator(unittest.TestCase):
    def test_parity_is_three_two(self):
        gen = codec.generator("parity", 3, 2)
        self.assertEqual(len(gen), 3)
        self.assertEqual([row[:] for row in gen], [[1, 0], [0, 1], [1, 1]])

    def test_vandermonde_shape_and_distinct_rows(self):
        gen = codec.generator("vandermonde", 4, 2)
        self.assertEqual(len(gen), 4)
        self.assertTrue(all(len(row) == 2 for row in gen))
        self.assertEqual(len({tuple(row) for row in gen}), 4)

    def test_repeat_needs_k1(self):
        self.assertEqual(codec.generator("repeat", 3, 1), [[1], [1], [1]])
        with self.assertRaises(ValueError):
            codec.generator("repeat", 3, 2)

    def test_unknown_scheme_is_an_error(self):
        with self.assertRaises(ValueError):
            codec.generator("reed-solomon-ish", 4, 2)


class TestParity(unittest.TestCase):
    def test_any_two_of_three_restore_bit_exactly(self):
        gen = codec.generator("parity", 3, 2)
        shards, shard_results, block_results = random_shards(11, 2, 3, 4, gen)
        for idxs in [(0, 1), (0, 2), (1, 2), (2, 1)]:
            got = codec.decode_results(gen, [(i, shard_results[i]) for i in idxs], 2, 3)
            self.assertEqual(got, block_results, "shards %r" % (idxs,))

    def test_all_three_also_restore(self):
        gen = codec.generator("parity", 3, 2)
        _, shard_results, block_results = random_shards(12, 2, 2, 3, gen)
        got = codec.decode_results(gen, list(enumerate(shard_results)), 2, 2)
        self.assertEqual(got, block_results)


class TestMDS(unittest.TestCase):
    def _all_k_subsets(self, n, k):
        out = []

        def rec(start, acc):
            if len(acc) == k:
                out.append(tuple(acc))
                return
            for i in range(start, n):
                rec(i + 1, acc + [i])

        rec(0, [])
        return out

    def test_any_k_of_n_restore_for_4_2_5_3_and_3_2(self):
        for n, k in [(4, 2), (5, 3), (3, 2)]:
            gen = codec.generator("vandermonde", n, k)
            _, shard_results, block_results = random_shards(20 + n, k, 2, 3, gen)
            for idxs in self._all_k_subsets(n, k):
                got = codec.decode_results(gen, [(i, shard_results[i]) for i in idxs], k, 2)
                self.assertEqual(got, block_results, "n=%d k=%d shards=%r" % (n, k, idxs))

    def test_k_plus_2_locates_one_wrong_shard(self):
        """n = k + 2 is the smallest n where a single bad shard can be placed:
        the k-subset that skips it decodes to the true answer, the ones that
        include it do not."""
        n, k = 4, 2
        gen = codec.generator("vandermonde", n, k)
        _, shard_results, block_results = random_shards(31, k, 2, 3, gen)
        bad = 2
        broken = list(shard_results)
        broken[bad] = [v ^ 1 for v in broken[bad]]
        clean = 0
        tainted = 0
        for idxs in self._all_k_subsets(n, k):
            got = codec.decode_results(gen, [(i, broken[i]) for i in idxs], k, 2)
            if bad not in idxs:
                clean += 1
                self.assertEqual(got, block_results)
            else:
                tainted += 1
                self.assertNotEqual(got, block_results,
                                    "a subset holding the bad shard must not "
                                    "silently produce the true answer")
        self.assertEqual(clean, 3)     # the 3 pairs that skip shard 2
        self.assertEqual(tainted, 3)   # the 3 pairs that include it


class TestMissingIsNotZero(unittest.TestCase):
    def test_fewer_than_k_raises_and_returns_nothing(self):
        gen = codec.generator("vandermonde", 4, 2)
        _, shard_results, _ = random_shards(41, 2, 2, 3, gen)
        with self.assertRaises(codec.NotEnoughShards):
            codec.decode_results(gen, [(0, shard_results[0])], 2, 2)
        with self.assertRaises(codec.NotEnoughShards):
            codec.decode_results(gen, [], 2, 2)

    def test_short_or_ragged_results_raise(self):
        gen = codec.generator("parity", 3, 2)
        with self.assertRaises(ValueError):
            codec.decode_results(gen, [(0, [1, 2]), (1, [3])], 2, 2)


class TestArithmetic(unittest.TestCase):
    def test_inverse_round_trip(self):
        rnd = random.Random(5)
        for _ in range(20):
            m = [[rnd.randrange(codec.P) for _ in range(3)] for _ in range(3)]
            try:
                inv = codec.mat_inv(m)
            except codec.SingularMatrix:
                continue
            ident = codec.mat_mul(m, inv)
            self.assertEqual(ident, [[1 if i == j else 0 for j in range(3)]
                                     for i in range(3)])

    def test_singular_matrix_raises_instead_of_guessing(self):
        with self.assertRaises(codec.SingularMatrix):
            codec.mat_inv([[1, 2], [2, 4]])   # row 2 = 2 * row 1 (mod P)

    def test_zero_has_no_inverse(self):
        with self.assertRaises(codec.SingularMatrix):
            codec.inv(0)


class TestRepetition(unittest.TestCase):
    def test_any_single_copy_restores(self):
        for copies in (["0badc0de"], ["0badc0de"] * 2, ["0badc0de"] * 3):
            self.assertEqual(codec.repetition_decode(copies), "0badc0de")

    def test_no_copy_raises(self):
        with self.assertRaises(codec.NotEnoughShards):
            codec.repetition_decode([])

    def test_disagreeing_copies_are_not_a_majority_guess(self):
        with self.assertRaises(codec.CopyMismatch):
            codec.repetition_decode(["0badc0de", "0badc0df"])
        # 2 vs 1 is still a disagreement: report it, do not vote silently.
        with self.assertRaises(codec.CopyMismatch):
            codec.repetition_decode(["0badc0de", "0badc0de", "0badc0df"])



class TestConsistency(unittest.TestCase):
    """With more than k shards, redundancy must be spent on *checking*, not just
    on surviving a missing shard: a wrong shard has to be caught."""

    def setUp(self):
        self.blocks = [[[5, 7, 11], [13, 17, 19]], [[23, 29, 31], [37, 41, 43]]]
        self.gen = codec.generator("parity", 3, 2)
        self.shards = codec.encode_rows(self.blocks, self.gen)
        self.x = [2, 3, 5]
        self.want = codec.dot_rows(self.blocks[0] + self.blocks[1], self.x)
        self.res = dict((s, codec.dot_rows(self.shards[s], self.x)) for s in range(3))

    def test_three_consistent_shards_decode_to_the_same_answer(self):
        blocks, checks = codec.decode_consistent(self.gen, self.res, 2, 2)
        self.assertEqual([v for blk in blocks for v in blk], self.want)
        self.assertEqual(checks, 3)

    def test_one_wrong_shard_is_caught_when_a_spare_shard_exists(self):
        bad = dict(self.res)
        bad[2] = [(v + 1) % codec.P for v in bad[2]]
        with self.assertRaises(codec.InconsistentShards):
            codec.decode_consistent(self.gen, bad, 2, 2)

    def test_exactly_k_shards_cannot_be_checked_and_we_say_so(self):
        only_two = {0: self.res[0], 1: self.res[1]}
        wrong = {0: self.res[0], 1: [(v + 1) % codec.P for v in self.res[1]]}
        blocks, checks = codec.decode_consistent(self.gen, only_two, 2, 2)
        self.assertEqual(checks, 1)
        wrong_blocks, checks = codec.decode_consistent(self.gen, wrong, 2, 2)
        self.assertEqual(checks, 1)
        self.assertNotEqual(wrong_blocks, blocks, "an MDS code cannot detect this; do not claim it can")

    def test_fewer_than_k_still_raises(self):
        with self.assertRaises(codec.NotEnoughShards):
            codec.decode_consistent(self.gen, {0: self.res[0]}, 2, 2)

    def test_mds_any_three_of_five_agree(self):
        gen = codec.generator("vandermonde", 5, 3)
        blocks = [[[1, 2], [3, 4]], [[5, 6], [7, 8]], [[9, 10], [11, 12]]]
        shards = codec.encode_rows(blocks, gen)
        x = [1, 4]
        res = dict((s, codec.dot_rows(shards[s], x)) for s in range(5))
        got, checks = codec.decode_consistent(gen, res, 3, 2)
        self.assertEqual(got, codec.decode_results(gen, [(0, res[0]), (1, res[1]), (2, res[2])], 3, 2))
        self.assertEqual(checks, 10)
        del res[3]
        del res[4]
        got2, checks2 = codec.decode_consistent(gen, res, 3, 2)
        self.assertEqual(got2, got)
        self.assertEqual(checks2, 1)


class TestLocate(unittest.TestCase):
    """T-04 F6: a self-consistent wrong shard (f=2) cannot be caught by the
    checksum.  With n >= k+2 the spare shards can name the culprit; with only
    k+1 they cannot, and the honest answer is "cannot name it", not a guess."""

    def _setup(self, kind, n, k):
        gen = codec.generator(kind, n, k)
        _, shard_results, block_results = random_shards(31 + n, k, 2, 3, gen)
        return gen, shard_results, block_results

    def test_four_of_four_with_one_lie_names_the_liar(self):
        gen, res, want = self._setup("vandermonde", 4, 2)
        bad = dict((s, res[s]) for s in range(4))
        bad[3] = [(v + 1) % codec.P for v in bad[3]]
        blocks, blamed = codec.decode_locate(gen, bad, 2, 2)
        self.assertEqual(blocks, want)
        self.assertEqual(blamed, 3)

    def test_blames_a_lie_in_any_position(self):
        gen, res, want = self._setup("vandermonde", 4, 2)
        for liar in range(4):
            bad = dict((s, res[s]) for s in range(4))
            bad[liar] = [(v + 7) % codec.P for v in bad[liar]]
            blocks, blamed = codec.decode_locate(gen, bad, 2, 2)
            self.assertEqual((blocks, blamed), (want, liar), "liar %d" % liar)

    def test_k_plus_one_cannot_name_anyone(self):
        gen, res, _ = self._setup("vandermonde", 4, 2)
        three = {0: res[0], 1: res[1], 2: res[2]}
        three[2] = [(v + 1) % codec.P for v in three[2]]
        with self.assertRaises(codec.NotEnoughShards):
            codec.decode_locate(gen, three, 2, 2)

    def test_two_liars_explain_nothing_and_are_refused(self):
        gen, res, _ = self._setup("vandermonde", 5, 2)
        bad = dict((s, res[s]) for s in range(5))
        for liar, delta in ((3, 1), (4, 2)):
            bad[liar] = [(v + delta) % codec.P for v in bad[liar]]
        with self.assertRaises(codec.InconsistentShards):
            codec.decode_locate(gen, bad, 2, 2)


if __name__ == "__main__":
    unittest.main()
