#!/usr/bin/env python3
"""
symbolic_check.py -- from-scratch replication of the delta=1 ternary slice.

The C harness (tri_probe.c) and this script share no code: the flow is
re-integrated here in double precision with a hand-written RK4, the slice and
every statistic are recomputed here.  If the two agree, the numbers in
RESULTS.md are a property of the Lorenz flow and of the project's classifier,
not of one program's bookkeeping.

Run:  python3 symbolic_check.py
"""
import math

SIGMA, RHO, BETA = 10.0, 28.0, 8.0 / 3.0
DT = 0.005
BURN = 4000
NSAMP = 200000
DELTA = 1.0


def deriv(s):
    x, y, z = s
    return (SIGMA * (y - x), x * (RHO - z) - y, x * y - BETA * z)


def step(s, dt):
    k1 = deriv(s)
    k2 = deriv(tuple(s[i] + 0.5 * dt * k1[i] for i in range(3)))
    k3 = deriv(tuple(s[i] + 0.5 * dt * k2[i] for i in range(3)))
    k4 = deriv(tuple(s[i] + dt * k3[i] for i in range(3)))
    return tuple(s[i] + dt / 6.0 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i])
                 for i in range(3))


def classify(v, delta):
    if v < -delta:
        return 0
    if v > delta:
        return 2
    return 1


def entropy1(seq):
    n = len(seq)
    c = [seq.count(k) for k in range(3)]
    return -sum((x / n) * math.log2(x / n) for x in c if x)


def entropy2(seq):
    n = len(seq) - 1
    c = {}
    for i in range(n):
        k = (seq[i], seq[i + 1])
        c[k] = c.get(k, 0) + 1
    return -sum((v / n) * math.log2(v / n) for v in c.values())


def lz_rate(seq, n_sym):
    """same estimator as tri_lz_rate: phrases c, rate = c*log2(c)/n"""
    trie = {}
    node = 0
    phrases = 0
    for i in range(min(n_sym, len(seq))):
        key = (node, seq[i])
        if key in trie:
            node = trie[key]
        else:
            trie[key] = len(trie) + 1
            phrases += 1
            node = 0
    if phrases < 2:
        return 0.0, phrases
    return phrases * math.log2(phrases) / min(n_sym, len(seq)), phrases


def main():
    s = (1.0, 1.0, 1.0)
    for _ in range(BURN):
        s = step(s, DT)

    print("=== symbolic_check.py: independent replication, 5 windows of "
          f"{NSAMP} samples (5 x 1000 t.u.) ===")
    rows = []
    for w in range(5):
        xs, zs = [], []
        for _ in range(NSAMP):
            s = step(s, DT)
            xs.append(s[0])
            zs.append(s[2])
        seq = [classify(x, DELTA) for x in xs]
        n = len(seq)

        occ = [seq.count(k) for k in range(3)]
        cnt = [[0] * 3 for _ in range(3)]
        for i in range(1, n):
            cnt[seq[i - 1]][seq[i]] += 1

        lz, ph = lz_rate(seq, 200000)

        sides, durs = [], []
        i = 0
        while i < n:
            k = seq[i]
            j = i
            while j < n and seq[j] == k:
                j += 1
            if k != 1:
                sides.append(k)
                durs.append(j - i)
            i = j
        t = [[0, 0], [0, 0]]
        for v in range(1, len(sides)):
            t[sides[v - 1] == 2][sides[v] == 2] += 1
        h = 0.0
        for a in range(2):
            row = sum(t[a])
            for b in range(2):
                if t[a][b]:
                    h -= (t[a][b] / (len(sides) - 1)) * math.log2(t[a][b] / row)
        # binned dwell entropy, same 10-sample bins as the C harness
        hist = [0] * 64
        for d in durs:
            hist[min(d // 10, 63)] += 1
        hd = -sum((c / len(durs)) * math.log2(c / len(durs)) for c in hist if c)

        rows.append(dict(w=w + 1, xmin=min(xs), xmax=max(xs), zmin=min(zs),
                         zmax=max(zs), L=occ[0] / n, C=occ[1] / n,
                         R=occ[2] / n, LR=cnt[0][2], RL=cnt[2][0],
                         h1=entropy1(seq), h2=entropy2(seq), lz=lz, ph=ph,
                         nv=len(sides), pother=t[0][1] / sum(t[0]),
                         potherR=t[1][0] / sum(t[1]), hside=h,
                         dwell=sum(durs) * DT / len(durs), hd=hd))
        print(f"window {w+1}: x[{min(xs):+.2f},{max(xs):+.2f}] "
              f"z[{min(zs):+.2f},{max(zs):+.2f}]  "
              f"L/C/R {occ[0]/n:.4f}/{occ[1]/n:.4f}/{occ[2]/n:.4f}  "
              f"L->R {cnt[0][2]}  R->L {cnt[2][0]}")

    def col(k):
        v = [r[k] for r in rows]
        m = sum(v) / len(v)
        sd = math.sqrt(sum((x - m) ** 2 for x in v) / len(v))
        return m, sd

    print("\n                    value      mean over 5 windows +- sd")
    for k, fmt, label in (("h1", "{:.4f}", "H1"), ("h2", "{:.4f}", "H2"),
                          ("lz", "{:.4f}", "LZ78(n=200k)"),
                          ("nv", "{:.1f}", "visits"),
                          ("pother", "{:.4f}", "P(other lobe | L)"),
                          ("potherR", "{:.4f}", "P(other lobe | R)"),
                          ("hside", "{:.4f}", "H(next lobe|current)"),
                          ("dwell", "{:.4f}", "dwell mean (t.u.)"),
                          ("hd", "{:.4f}", "H(dwell bins)")):
        m, sd = col(k)
        print(f"  {label:<22} " + " ".join(fmt.format(r[k]) for r in rows) +
              f"   {fmt.format(m)} +- {fmt.format(sd)}")

    m, sd = col("hside")
    print(f"\n  H(next lobe|current) = {m:.4f} +- {sd:.4f} bits/visit")
    print(f"  visits per t.u.      = {col('nv')[0]/1000:.4f}")
    print(f"  -> {m * col('nv')[0] / 1000:.3f} bits per t.u. from the pure "
          f"itinerary")
    rate = col("nv")[0] * (m + col("hd")[0]) / NSAMP
    print(f"  semi-Markov model    = {col('nv')[0]:.0f} * ({m:.4f} + "
          f"{col('hd')[0]:.4f}) / {NSAMP} = {rate:.5f} bits/symbol "
          f"= {rate/DT:.3f} bits/t.u.")
    print(f"  flow ceiling         = {1.3068*DT:.5f} bits/symbol "
          f"(= 1.3068 bits/t.u.)")
    print(f"\ncompare against results-raw.txt sections 0, 2, 3 and 10.")


if __name__ == "__main__":
    main()
