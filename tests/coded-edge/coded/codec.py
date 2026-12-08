"""Coded computation over GF(65521) for the mini-team shard work (stdlib only).

Three schemes, all producing the same interface: k blocks of rows go in, n
shards of rows come out, and any k of the n shard *results* are enough to get
the k block results back bit-exactly.

    parity(3,2)       E = [[1,0],[0,1],[1,1]]      -- cheapest redundancy
    vandermonde(n,k)  E[i][j] = (i+1)^j mod P      -- MDS, any k rows invertible
    repeat(n,1)       E = [[1],[1],[1]]            -- non-linear tasks (crc)

Why P = 65521: the board returns four hex digits per result cell, and 65521 is
the largest prime below 2^16, so every field element fits in one cell and the
matrix inverse the Mac computes mod P is the inverse the board's arithmetic
already implies.  The board itself only ever does `A_shard * x` with every step
mod P (协议.md), which is exactly linear over this field.
"""
from itertools import combinations

P = 65521


class NotEnoughShards(Exception):
    """Fewer than k shards: the answer is unknown, not zero (L02)."""


class SingularMatrix(Exception):
    """No inverse. Guessing one would be a wrong answer dressed as a right one."""


class CopyMismatch(Exception):
    """Repeated copies disagree; that is a finding, not a majority vote."""


class InconsistentShards(Exception):
    """More than k shards arrived and different k-subsets decode to different
    answers: at least one shard is wrong, so no answer is known."""


def inv(a):
    a %= P
    if a == 0:
        raise SingularMatrix("0 has no inverse mod %d" % P)
    return pow(a, P - 2, P)          # Fermat: P is prime


def mat_mul(a, b):
    n, m, q = len(a), len(b), len(b[0])
    return [[sum(a[i][t] * b[t][j] for t in range(m)) % P for j in range(q)]
            for i in range(n)]


def mat_inv(m):
    """Gauss-Jordan mod P on [m | I]; raises SingularMatrix instead of returning
    a partially reduced matrix."""
    n = len(m)
    if n == 0 or any(len(row) != n for row in m):
        raise ValueError("matrix must be square and non-empty")
    a = [[v % P for v in row] + [1 if i == j else 0 for j in range(n)]
         for i, row in enumerate(m)]
    for col in range(n):
        piv = next((r for r in range(col, n) if a[r][col]), None)
        if piv is None:
            raise SingularMatrix("column %d has no pivot" % col)
        a[col], a[piv] = a[piv], a[col]
        f = inv(a[col][col])
        a[col] = [(v * f) % P for v in a[col]]
        for r in range(n):
            if r != col and a[r][col]:
                g = a[r][col]
                a[r] = [(a[r][c] - g * a[col][c]) % P for c in range(2 * n)]
    return [row[n:] for row in a]


def generator(kind, n, k):
    """n x k encoding matrix."""
    if kind == "parity":
        if (n, k) != (3, 2):
            raise ValueError("parity encoding is (n,k) = (3,2)")
        return [[1, 0], [0, 1], [1, 1]]
    if kind == "vandermonde":
        if not 1 <= k <= n:
            raise ValueError("need 1 <= k <= n")
        if n > 64:
            raise ValueError("n > 64 would make a shard line too long")
        return [[pow((i + 1) % P, j, P) for j in range(k)] for i in range(n)]
    if kind == "repeat":
        if k != 1:
            raise ValueError("repetition code is (n,1)")
        return [[1] for _ in range(n)]
    raise ValueError("unknown encoding %r" % (kind,))


def encode_rows(blocks, gen):
    """blocks: k lists of w rows, each row a list of values mod P.
    Returns n shards with the same shape (E applied to the blocks)."""
    k = len(gen[0])
    if len(blocks) != k:
        raise ValueError("expected %d blocks, got %d" % (k, len(blocks)))
    w = len(blocks[0])
    if w == 0 or any(len(b) != w for b in blocks):
        raise ValueError("all blocks must have the same non-zero row count")
    cols = len(blocks[0][0])
    if any(len(row) != cols for b in blocks for row in b):
        raise ValueError("ragged block")
    out = []
    for coeffs in gen:
        shard = []
        for pos in range(w):
            row = [0] * cols
            for j, c in enumerate(coeffs):
                if c:
                    src = blocks[j][pos]
                    for x in range(cols):
                        row[x] = (row[x] + c * src[x]) % P
            shard.append(row)
        out.append(shard)
    return out


def dot_rows(rows, vec):
    """The board's `mv`: one dot product per row, every step mod P."""
    if any(len(row) != len(vec) for row in rows):
        raise ValueError("vector length does not match the rows")
    return [sum(a * b for a, b in zip(row, vec)) % P for row in rows]


def decode_results(gen, pairs, k, w):
    """pairs: [(shard_index, [w result values])], at least k of them.
    Returns the k block results (each w values) in block order."""
    if len(pairs) < k:
        raise NotEnoughShards("have %d shard(s), need %d" % (len(pairs), k))
    pairs = pairs[:k]
    for idx, vals in pairs:
        if len(vals) != w:
            raise ValueError("shard %r returned %d values, expected %d" % (idx, len(vals), w))
    sub = [gen[i] for i, _ in pairs]
    inv_sub = mat_inv(sub)
    out = []
    for j in range(k):
        vals = [0] * w
        for t, (_, ys) in enumerate(pairs):
            c = inv_sub[j][t]
            if c:
                for pos in range(w):
                    vals[pos] = (vals[pos] + c * ys[pos]) % P
        out.append(vals)
    return out


def decode_consistent(gen, results, k, w):
    """Decode every k-subset of the shards that arrived and require agreement.

    With exactly k shards there is nothing to check: any k values decode to some
    answer (MDS), so a wrong shard is invisible - say so instead of pretending.
    With k+1 or more, differing subsets prove a shard is wrong.
    """
    avail = sorted(results)
    if len(avail) < k:
        raise NotEnoughShards("have %d shard(s), need %d" % (len(avail), k))
    combos = list(combinations(avail, k))
    base = decode_results(gen, [(s, results[s]) for s in combos[0]], k, w)
    for combo in combos[1:]:
        other = decode_results(gen, [(s, results[s]) for s in combo], k, w)
        if other != base:
            raise InconsistentShards(
                "k-subsets %r and %r decode differently: at least one of shards %r is wrong"
                % (combos[0], combo, avail))
    return base, len(combos)


def decode_locate(gen, results, k, w):
    """Name the one wrong shard and decode from the rest (T-04 F6/F7).

    Only possible with at least k+2 shards: remove one candidate at a time and
    ask whether what is left is self-consistent.  With exactly k+1 shards the
    removal always leaves exactly k, and k MDS values decode to *some* answer,
    so every candidate looks innocent - that case is refused instead of guessed.

    Returns (blocks, blamed_shard).  Raises NotEnoughShards when there are too
    few shards to try, and InconsistentShards when no single shard (or more than
    one) explains the disagreement - the answer is then unknown.
    """
    avail = sorted(results)
    if len(avail) < k + 2:
        raise NotEnoughShards("naming a wrong shard needs %d (k+2), have %d"
                              % (k + 2, len(avail)))
    blamed, answer = [], None
    for suspect in avail:
        rest = dict((s, results[s]) for s in avail if s != suspect)
        try:
            blocks, _checks = decode_consistent(gen, rest, k, w)
        except InconsistentShards:
            continue
        blamed.append(suspect)
        answer = blocks
    if len(blamed) != 1:
        raise InconsistentShards(
            "no single shard explains it (candidates %r of %r): at least two are wrong"
            % (blamed, avail))
    return answer, blamed[0]


def assemble(block_results):
    """Flatten k blocks of w results back into the one w*k long answer."""
    return [v for block in block_results for v in block]


def repetition_decode(copies):
    """Non-linear tasks: any one copy restores; copies that disagree are
    reported instead of voted on."""
    if not copies:
        raise NotEnoughShards("no copy came back")
    if len(set(copies)) > 1:
        raise CopyMismatch("copies disagree: %r" % (sorted(set(copies)),))
    return copies[0]
