#!/usr/bin/env python3
"""Decide whether the memory should become a graph, using the cells on the stick.

Three questions, because the first one decides whether the other two mean
anything:

Q1  Is the cut T-invariant?  bench_main.c says it must be ("It is unbiased, so
    the fixed point must not move with T").  If it does not move, every cell of
    a run samples one attractor and the memory collapses to a point per run --
    a "graph" would be a bag of unconnected dots.  Measured as eta^2: the share
    of cut variance explained by T, with T permuted inside each run so run-level
    offsets cannot leak in.

Q2  Is the scatter at fixed T smaller than the T effect?  This decides whether
    memories are mergeable at all: if two runs at the same T disagree as much
    as two different T do, there is nothing to merge.

Q3  Does h_closed - h_open grow with log2(T)?  If the eye injects its own state
    into the symbol stream, the amount should scale with how long it integrates.
    If it is flat, the gap is quantisation jitter and the reading does not hold.

Q1b Which number does the cut actually hold still?  Six coordinates are three
    intervals: (a, b) is one axis' two edges.  Rewritten as (middle, half-gap)
    that is the same information in a basis where the reference is explicit.
    Nothing says which of the two the attractor pins, so the orientation of the
    cloud is measured rather than assumed, and the middle it converges to is
    compared with the one it was seeded with.

Every test is a permutation test, so no distribution is assumed.  Coordinates
are normalised by the half-widths the firmware itself uses (8,8,8,8,6,6): a 0.1
in the report is a tenth of a natural half-width on every axis.

  ./flow_check.py /Volumes/CHAOS/chaos/mem.bin
  ./flow_check.py ~/run1.log ~/run2.log      # parse monitor logs instead
  ./flow_check.py --calibrate      # prove the stats separate signal from noise
"""
import argparse
import math
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mem_dump  # noqa: E402  (same directory, byte-identical record layout)

HALF = (8.0, 8.0, 8.0, 8.0, 6.0, 6.0)   # cut_t half-widths, bench_main.c
B_PERM = 4000                            # permutation draws
Z_POWER = 2.8                            # z(.975)+z(.80): 80% power, alpha .05


def norm_cut(cut):
    return [c / h for c, h in zip(cut, HALF)]


def dist(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def log2t(T):
    return math.log2(max(T, 1))


# ---------------------------------------------------------------- statistics
def eta2(cells, b=B_PERM):
    """Share of cut variance explained by T.  Null: shuffle the T label inside
    each run, keeping every run's own offset, and ask only whether T carries
    information beyond 'this run differs from that one'."""
    pool = [norm_cut(c["cut"]) for c in cells]

    def stat(labelled):
        by_t, ss_tot, ss_bet = {}, 0.0, 0.0
        for T, v in labelled:
            by_t.setdefault(T, []).append(v)
        grand = [sum(v[j] for _, v in labelled) / len(labelled) for j in range(6)]
        for _, v in labelled:
            ss_tot += sum((v[j] - grand[j]) ** 2 for j in range(6))
        for vs in by_t.values():
            m = [sum(v[j] for v in vs) / len(vs) for j in range(6)]
            ss_bet += len(vs) * sum((m[j] - grand[j]) ** 2 for j in range(6))
        return ss_bet / ss_tot if ss_tot > 0 else 0.0

    obs = stat([(c["T"], pool[i]) for i, c in enumerate(cells)])
    rng = random.Random(20261110)
    hits, i = 0, 0
    runs = {}
    for k, c in enumerate(cells):
        runs.setdefault(c["run"], []).append(k)
    for _ in range(b):
        perm = []
        for idx in runs.values():
            Ts = [cells[k]["T"] for k in idx]
            rng.shuffle(Ts)
            perm += [(t, pool[k]) for t, k in zip(Ts, idx)]
        if stat(perm) >= obs:
            hits += 1
    return obs, (hits + 1) / (b + 1)


def scatter(cells):
    """Q2.  Between-run scatter at fixed T vs between-T spread inside a run,
    both as RMS distance from their own group mean, in normalised units."""
    def rms(groups_of_v):
        tot, n = 0.0, 0
        for vs in groups_of_v:
            if len(vs) < 2:
                continue
            m = [sum(v[j] for v in vs) / len(vs) for j in range(6)]
            tot += sum(dist(v, m) ** 2 for v in vs)
            n += len(vs)
        return math.sqrt(tot / n) if n else float("nan")

    by_t, by_run = {}, {}
    for c in cells:
        v = norm_cut(c["cut"])
        by_t.setdefault((c["unit"], c["T"]), []).append(v)
        by_run.setdefault((c["unit"], c["run"]), []).append(v)
    return rms(list(by_t.values())), rms(list(by_run.values()))


def slope_test(cells, b=B_PERM):
    """Q3.  d = h_closed - h_open against log2 T.  Permutation of d inside each
    run, so a run whose whole level sits high cannot fake a trend."""
    pts = [(log2t(c["T"]), c["h_closed"] - c["h_open"], c["run"]) for c in cells]
    n = len(pts)
    if n < 3:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None

    def fit(yv):
        b = sum((x - mx) * (y - my) for x, y in zip(xs, yv)) / sxx
        a = my - b * mx
        resid = [y - (a + b * x) for x, y in zip(xs, yv)]
        sse = sum(r * r for r in resid)
        ss_tot = sum((y - my) ** 2 for y in yv)
        return (b, a, math.sqrt(sse / max(n - 2, 1)),
                1.0 - sse / ss_tot if ss_tot > 0 else 0.0)

    slope, a, sigma, r2 = fit(ys)
    b_obs = slope
    rng = random.Random(20261111)
    runs = {}
    for i, p in enumerate(pts):
        runs.setdefault(p[2], []).append(i)
    hits = 0
    for _ in range(b):
        yv = list(ys)
        for idx in runs.values():
            vals = [ys[i] for i in idx]
            rng.shuffle(vals)
            for i, v in zip(idx, vals):
                yv[i] = v
        if abs(fit(yv)[0]) >= abs(b_obs):
            hits += 1
    by_t = {}
    for (x, d, _), c in zip(pts, cells):
        by_t.setdefault(c["T"], []).append(d)
    return dict(n=n, slope=slope, intercept=a, sigma=sigma, r2=r2,
                p=(hits + 1) / (b + 1), sd_x=math.sqrt(sxx / n),
                span=max(xs) - min(xs), by_t=by_t)


def cells_needed(sigma, sd_x, span, effect):
    """Cells needed to see a total drift of `effect` across the T span at 80%
    power.  Cell-level formula, hence a lower bound: cells in one run are not
    independent."""
    if span <= 0 or sd_x <= 0:
        return float("inf")
    return (Z_POWER * sigma / (sd_x * (effect / span))) ** 2


def detectable(sigma, sd_x, span, n):
    """Smallest total drift across the span that n cells could resolve."""
    return Z_POWER * sigma / (sd_x * math.sqrt(n)) * span if n else float("nan")


# ------------------------------------------------------------------- report
SEED_CUT = (-5.0, 5.0, -5.0, 5.0, 20.0, 30.0)


def cut_shape(cells):
    """How far the cut actually travels, on an absolute scale.

    eta^2 and a permutation p only compare movement to run-to-run scatter, and
    that scatter is ~0.003 of a half-width here -- so a movement of 0.01 scores
    as highly significant while being 1% of anything that matters.  This returns
    the sizes themselves: the largest gap between any two T means, the repeat
    scatter, and the distance from the seed the run started on."""
    Ts = sorted({c["T"] for c in cells})
    if len(Ts) < 2:
        return None

    def mean(vs):
        return [sum(v[j] for v in vs) / len(vs) for j in range(6)]

    means, var_parts = {}, []
    for T in Ts:
        vs = [norm_cut(c["cut"]) for c in cells if c["T"] == T]
        means[T] = mean(vs)
        if len(vs) > 1:
            var_parts.append(sum((v[j] - means[T][j]) ** 2
                                 for v in vs for j in range(6)) / (len(vs) - 1))
    spread = max(dist(means[a], means[b])
                 for i, a in enumerate(Ts) for b in Ts[i + 1:])
    centre = mean([norm_cut(c["cut"]) for c in cells])
    return dict(spread=spread,
                noise=math.sqrt(sum(var_parts) / len(var_parts)) if var_parts else None,
                norm=math.sqrt(sum(x * x for x in centre)),
                seed=dist(centre, norm_cut(SEED_CUT)),
                by_T=means, lo=Ts[0], hi=Ts[-1])


def nearest_same_T(cells):
    """Retrieval test: take a cell, set its own run aside, and ask whether the
    closest remaining memory was made at the same T.  Chance is 1/len(Ts).
    Well above chance means memories cluster by T, which is the precondition for
    merging them and for a T-indexed graph."""
    runs = {c["run"] for c in cells}
    Ts = {c["T"] for c in cells}
    if len(runs) < 2 or len(Ts) < 2:
        return None
    hits = tot = 0
    for c in cells:
        v = norm_cut(c["cut"])
        best, bT = float("inf"), None
        for o in cells:
            if o["run"] == c["run"]:
                continue
            dd = dist(v, norm_cut(o["cut"]))
            if dd < best:
                best, bT = dd, o["T"]
        if bT is not None:
            tot += 1
            hits += bT == c["T"]
    return (hits / tot, tot, 1.0 / len(Ts)) if tot else None


# ---- the reference question: what does the cut hold still? -----------------
# Six numbers are three intervals, not six coordinates: (a, b) is one axis'
# lower and upper edge.  Rewrite each pair as
#
#     mid = (a + b) / 2      the middle -- the reference a balanced code orbits
#     gap = (b - a) / 2      the half-width -- the span itself
#
# which carries exactly the same information in a basis where the reference is
# a coordinate instead of an assumption.  Neither is privileged a priori, so do
# not assume which one the attractor pins: measure the orientation of the cloud.
# alpha = atan2(sd_gap, sd_mid) in degrees is that orientation.  Near 0 the pair
# translates and the width is the invariant; near 90 the width breathes and the
# middle is the invariant.  Whichever survives is the system's own zero, and the
# distance between it and the seeded middle is how far the loop moved the origin
# it was handed.
AXES = ("x", "y", "z")


def poles(cell, axis):
    """One axis -> (middle, half-gap) in half-widths."""
    a, b = 2 * axis, 2 * axis + 1
    h = HALF[a]
    return ((cell["cut"][a] + cell["cut"][b]) / 2.0 / h,
            (cell["cut"][b] - cell["cut"][a]) / 2.0 / h)


def reference(cells):
    """Per axis: which of (middle, half-gap) the attractor holds, how tightly,
    and where that invariant sits -- including how far the measured middle is
    from the middle the run was seeded with.  The latter is the reference the
    system actually converges to, as opposed to the one it was handed."""
    out = {}
    for i, name in enumerate(AXES):
        pts = [poles(c, i) for c in cells]
        n = len(pts)
        mm = sum(p[0] for p in pts) / n
        gm = sum(p[1] for p in pts) / n
        sm = math.sqrt(sum((p[0] - mm) ** 2 for p in pts) / n)
        sg = math.sqrt(sum((p[1] - gm) ** 2 for p in pts) / n)
        if sm == 0.0 and sg == 0.0:
            alpha = float("nan")          # no variation at all: nothing to orient
        else:
            alpha = math.degrees(math.atan2(sg, sm))
        if sm > 1.3 * sg:
            held = "gap"                  # middle free, width pinned
        elif sg > 1.3 * sm:
            held = "mid"                  # width free, middle pinned
        else:
            held = "tie"                  # neither dominates: not separable
        a = 2 * i
        by_run = {}
        for c in cells:
            by_run.setdefault(c["run"], []).append(poles(c, i)[0])
        means = {r: sum(v) / len(v) for r, v in by_run.items()}
        out[name] = dict(mid=mm, gap=gm, sd_mid=sm, sd_gap=sg, alpha=alpha,
                         held=held, by_run=means,
                         run_spread=(max(means.values()) - min(means.values())
                                     if len(means) > 1 else 0.0),
                         seed_mid=(SEED_CUT[a] + SEED_CUT[a + 1]) / 2.0 / HALF[a],
                         seed_gap=(SEED_CUT[a + 1] - SEED_CUT[a]) / 2.0 / HALF[a],
                         shift=mm - (SEED_CUT[a] + SEED_CUT[a + 1]) / 2.0 / HALF[a])
    return out


def _donor(t):
    """code[0..2] as the firmware records it: the unit/run/phase of the cell
    this run started from.  Zero means the field was never filled: no seed."""
    u = chr(t[0]) if 32 <= t[0] < 127 else "?"
    return f"{u}/{t[1]}/{t[2]}"


def report(cells, target=0.007):
    runs = sorted({c["run"] for c in cells})
    Ts = sorted({c["T"] for c in cells})
    units = sorted({c["unit"] for c in cells})
    print(f"{len(cells)} cells, {len(runs)} run(s), T={Ts}, unit(s) {units}")
    per = {}
    for c in cells:
        per[(c["run"], c["T"])] = per.get((c["run"], c["T"]), 0) + 1
    print(f"cells per (run,T): {sorted(set(per.values()))}"
          f"   <- 1 means no T was measured twice inside a run\n")

    # Provenance.  Only mem.bin cells carry it; a console log does not.  This is
    # the line that separates "the perturbation was in play" from "the stick was
    # not mounted and the run started from whatever NVS held", which otherwise
    # look exactly the same in the cut.
    prov = [(r, [c for c in cells if c["run"] == r and "seed" in c])
            for r in runs]
    prov = [(r, cs) for r, cs in prov if cs]
    if prov:
        print("provenance: the cell each run started from (mem.bin only)")
        for r, cs in prov:
            seeds = [c for c in cs if c["seed"]]
            if not seeds:
                print(f"    run {r:<4} -- cold: nothing was seeded, so no "
                      f"perturbation was in play")
                continue
            ds = sorted({tuple(c["code"][:3]) for c in seeds})
            note = ", ".join(_donor(t) for t in ds)
            if len(ds) > 1:
                note += f"  (mixed: {len(ds)} sources inside one run)"
            if any(t[0] == ord("F") for t in ds):
                note += "  <- forged mark (mem_write.py)"
            print(f"    run {r:<4} water {note}")
        print()

    e2, p1 = eta2(cells)
    within, between = scatter(cells)

    print("Q1  is the cut a function of T?")
    frozen = False
    per_t = {}
    for c in cells:
        per_t[c["T"]] = per_t.get(c["T"], 0) + 1
    if min(per_t.values()) < 2:
        print("    eta^2 withheld: with one cell per T it equals 1 by construction")
        print(f"    and its permutation p says nothing (got {p1:.2f})")
    else:
        print(f"    eta^2 = {e2:6.3f}  p = {p1:6.4f}"
              f"   (share of cut variance explained by T -- relative only)")
    shape = cut_shape(cells)
    if shape is None:
        print("    -> undecidable: need at least two distinct T.")
    else:
        print("    mean cut by T, in half-widths:")
        for T, m in shape["by_T"].items():
            print(f"      T={T:<5} " + " ".join(f"{x:+6.3f}" for x in m))
        rel = shape["spread"] / shape["norm"]
        print(f"    largest gap between any two T: {shape['spread']:.4f} half-widths"
              f"  ({rel:.1%} of the cut's own size)")
        ratio = (shape["spread"] / shape["noise"]
                 if shape["noise"] else float("inf"))
        if shape["noise"] is not None:
            print(f"    run-to-run scatter at fixed T: {shape['noise']:.4f}"
                  f"   -> effect/noise = {ratio:.1f}")
            if ratio > 3:
                print("    (that ratio can look huge purely because the noise is")
                print("     tiny; the absolute size is what decides whether a graph")
                print("     over T would have any edges)")
        print(f"    settled cut sits {shape['seed']:.3f} half-widths from the seed"
              f" constant")
        if shape["noise"] is not None and ratio <= 2:
            print("    -> UNRESOLVED: the movement sits inside the run-to-run noise,")
            print("       so T is neither shown to move the cut nor shown to spare it.")
        elif rel < 0.05:
            frozen = True
            print("    -> FROZEN: T does not move the fixed point in any way that")
            print(f"       matters: {shape['spread']:.4f} half-widths across the whole"
                  f" span, while the gap")
            print(f"       from the seed is {shape['seed'] / shape['spread']:.0f}x"
                  " larger. T is not the axis this system moves along.")
            print("       A graph over T is one dot per run.")
        else:
            print("    -> T moves the attractor, and by more than the noise.")

    print("\nQ1b what does the cut hold still?  (six numbers are three"
          " intervals; each pair -> middle + half-gap)")
    ref = reference(cells)
    if len(cells) < 2:
        print(f"    only {len(cells)} cell: nothing to compare it against.")
        for name in AXES:
            r = ref[name]
            print(f"    {name}    middle {r['mid']:+.4f}  half-gap {r['gap']:.4f}"
                  f"   (seed {r['seed_mid']:+.4f}, moved {r['shift']:+.4f})")
        print("    a spread needs two cells; this is one point, not a shape.")
        return
    print("    axis   middle  (sd)          half-gap  (sd)          held  ratio"
          "   cloud")
    marginal = []
    for name in AXES:
        r = ref[name]
        al = " n/a" if r["alpha"] != r["alpha"] else f"{r['alpha']:4.0f}"
        rr = (r["sd_mid"] / r["sd_gap"] if r["sd_gap"] else float("inf"))
        if 1.3 <= rr < 2.0:
            marginal.append(f"{name} {rr:.1f}x")
        rs = "   n/a" if rr == float("inf") else f"{rr:5.1f}x"
        print(f"    {name}    {r['mid']:+.4f} ({r['sd_mid']:.4f})     "
              f"{r['gap']:.4f} ({r['sd_gap']:.4f})     {r['held']:5s} "
              f"{rs}  {al} deg")
    print("    (cloud 0 deg = the pair translates, width pinned; 90 deg = it")
    print("     breathes, middle pinned.  sd is over every cell, so it carries")
    print("     both the T effect and the run-to-run scatter.  ratio = sd_mid /")
    print("     sd_gap: 'gap' is a threshold call at 1.3x, the ratio is the datum)")
    if marginal:
        print(f"    note: {'; '.join(marginal)} sits close to the 1.3x cut-off --")
        print("          read it as 'not separable at this n', not as a verdict.")
    pinned = [n for n in AXES if ref[n]["held"] == "gap"]
    loose = [n for n in AXES if ref[n]["held"] == "mid"]
    # A ratio only says which pole is tighter.  Whether either pole is actually
    # free is an absolute question: 0.02 half-widths is small enough that the
    # memory cannot tell two states apart across it, so below that the pole is
    # pinned no matter who wins the ratio.
    FREE = 0.02
    floating = [n for n in AXES if max(ref[n]["sd_mid"], ref[n]["sd_gap"]) > FREE]
    if not floating:
        print("    -> nothing on these axes is free: both poles are pinned on")
        print("       every axis. The ratio only says which pin is tighter.")
        if len(pinned) == len(AXES):
            print("       Width wins everywhere, but the middle is repeatable too --")
            print("       it is a coordinate to store, not a degree of freedom.")
        elif len(loose) == len(AXES):
            print("       Middle wins everywhere; the widths are the looser pin.")
        if marginal:
            print(f"       ({', '.join(marginal)}: closer to a tie than the others)")
    elif len(pinned) == len(AXES):
        print(f"    -> width held on every axis; {', '.join(floating)} lets its")
        print("       middle float, so the state is a triple of spans plus a free")
        print("       translation rather than a point.")
    elif len(loose) == len(AXES):
        print(f"    -> middle held on every axis; {', '.join(floating)} lets its")
        print("       width float, so the reference is real and the spans are the")
        print("       free part.")
    elif pinned:
        print(f"    -> mixed: {', '.join(pinned)} hold their width, "
              f"{', '.join(loose)} hold their middle"
              f" (marginal: {', '.join(marginal) or 'none'}).")
    else:
        print("    -> neither pole dominates on every axis; not separable at n="
              f"{len(cells)}.")
    print("    the middle the system converges to, against the one it was given:")
    for name in AXES:
        r = ref[name]
        print(f"      {name}  {r['mid']:+.4f}   seed {r['seed_mid']:+.4f}"
              f"   moved {r['shift']:+.4f}   runs differ by {r['run_spread']:.4f}")
    far = {n: ref[n] for n in AXES if abs(ref[n]["shift"]) > 0.05}
    if far:
        n0 = max(far, key=lambda n: abs(far[n]["shift"]))
        r0 = far[n0]
        print(f"    -> {n0} sits {r0['shift']:+.3f} half-widths off the seeded")
        print(f"       reference yet repeats to {r0['run_spread']:.4f} between runs.")
        print("       The loop has a preferred reference of its own and it is not")
        print("       the one it was seeded with, so a zero taken from the seed is")
        print("       a label on a coordinate; the one the system actually holds")
        print(f"       is the measured {r0['mid']:+.4f}.")
    else:
        print("    -> the measured middles agree with the seeded ones on every")
        print("       axis: the seed constant doubles as the system's own")
        print("       reference, and 0 is a state it holds.")

    print("\nQ2  are two memories of the same T closer than two of different T?")
    if within != within or between != between:
        print(f"    scatter at fixed T = {within:.4f}, across T = {between:.4f}"
              f" (a repeat has to exist first)")
    else:
        print(f"    scatter at fixed T (between runs) = {within:.4f}"
              f"   spread across T = {between:.4f}")
    nn = nearest_same_T(cells)
    if nn is None:
        print("    -> undecidable: need two runs and at least two T values.")
    else:
        acc, tot, chance = nn
        print(f"    nearest memory from another run shares its T:"
              f" {acc:.0%} of {tot} cells (chance {chance:.0%})")
        if acc >= chance * 2:
            print("    -> reproducible: the same T lands in the same place, so merging")
            print("       two runs is safe.")
            if shape and shape["spread"] / shape["norm"] < 0.05:
                print("       But Q1 says that place is the same for every T: a store")
                print("       would hold N copies of one point, not N memories.")
        elif acc <= chance * 1.3:
            print("    -> not separable by T: a memory cannot find its own kind.")
            print("       Whatever separates memories, the stick is not recording it.")
        else:
            print("    -> borderline: some clustering, not enough to bank on.")

    st = slope_test(cells)
    print("\nQ3  does the eye's entropy injection grow with log2 T?")
    if st is None:
        print("    -> undecidable: fewer than 3 cells.")
        return
    for T in sorted(st["by_t"]):
        ds = st["by_t"][T]
        print(f"    T={T:<5} n={len(ds):<3} h_closed-h_open = {sum(ds) / len(ds):+.5f}")
    print(f"    slope = {st['slope']:+.6f} bits/symbol per doubling"
          f"   R^2 = {st['r2']:.2f}   p = {st['p']:.4f}")
    drift = st["slope"] * st["span"]
    print(f"    drift across T = {drift:+.5f} bits/symbol"
          f"   (residual sigma = {st['sigma']:.5f})")
    dn = detectable(st["sigma"], st["sd_x"], st["span"], st["n"])
    excluded = abs(drift) + dn < target
    if st["p"] < 0.05 and st["slope"] > 0:
        print("    -> grows: injected state scales with integration time.")
    elif st["p"] < 0.05:
        print("    -> shrinks with T: the opposite of the injection story.")
    elif excluded:
        print(f"    -> flat, and the {target:.3f} hypothesis is excluded: even the")
        print(f"       edge of resolution ({dn:.5f}) sits below it. The gap does not")
        print("       scale with how long the eye integrates, it is a standing offset.")
    else:
        print("    -> unresolved at this n: flat cannot be separated from the")
        print(f"       {target:.3f} you are looking for. More runs would separate them.")

    print("\nPOWER  what this design can and cannot see")
    dn = detectable(st["sigma"], st["sd_x"], st["span"], st["n"])
    print(f"    n={st['n']} cells, sigma={st['sigma']:.5f}"
          f" -> smallest resolvable drift {dn:.5f}")
    print(f"    the effect in question is {target:.5f} -> "
          f"{'resolvable' if dn <= target else 'BELOW the noise floor'}")
    for eff in (0.002, 0.005, 0.007, 0.015):
        need = cells_needed(st["sigma"], st["sd_x"], st["span"], eff)
        r = math.ceil(need / max(len(Ts), 1)) if need == need else 0
        r = max(r, 2)      # one run can never show repeatability
        print(f"    to resolve {eff:.3f}: ~{need:5.0f} cells = at least {r:3d} runs"
              f" (~{r * 5.7:.0f} min at 5.7 min/run)")

    print("\nBOTTOM LINE")
    if shape is None or st is None:
        print("    not enough data to close either question")
        return
    d0 = sum(sum(v) for v in st["by_t"].values()) / st["n"]
    print(f"    the flow is real: h_closed - h_open = {d0:+.5f} bits/symbol"
          f" in every phase")
    print(f"    entropy gap vs T: drift {drift:+.5f} over a {shape['hi']}x span,"
          f" p={st['p']:.2f}, resolution {dn:.5f}")
    print(f"    cut vs T: {shape['spread']:.4f} half-widths across the span,"
          f" {shape['seed']:.2f} to the seed constant")
    w = "/".join(f"{ref[n]['gap']:.3f}" for n in AXES)
    mid_v = "/".join(f"{ref[n]['mid']:+.3f}" for n in AXES)
    if frozen and excluded:
        print("    => memory B should be a CONSTANT, not a graph: three widths")
        print(f"       {w} half-widths, a middle {mid_v} that repeats but is")
        print(f"       not the seeded one, and a standing {d0:.4f} bits/symbol gap.")
        print("       All of it is measurable, so store the measured values; T")
        print("       still has nothing to hold.")
    elif frozen:
        print("    => the cut is frozen, so a T-indexed graph has nothing to hold;")
        print("       the entropy drift is still unresolved at this n.")
    elif excluded:
        print("    => the cut does move with T, so the graph has edges; the entropy")
        print("       gap does not scale, so weight edges by cut distance, not by d.")
    else:
        print("    => the data do not close the question; the caveats above are the")
        print("       state of knowledge, not a green light.")


# ------------------------------------------------- reading a monitor log
# One file = one run: it is one boot of one unit.  Only the committed phase
# verdicts are read, never the ticks: a tick is a running estimate, the verdict
# is the same number that lands in mem_cell_t.
PH_HDR = re.compile(r"=====\s*phase (\d+)\s+g=([-\d.]+)\s+T=(\d+)\s+"
                    r"(\d+) control steps")
SETTLED = re.compile(r"settled\s+x\[\s*(-?[\d.]+)\s+(-?[\d.]+)\]"
                     r"\s+y\[\s*(-?[\d.]+)\s+(-?[\d.]+)\]"
                     r"\s+z\[\s*(-?[\d.]+)\s+(-?[\d.]+)\]")
METRIC = re.compile(r"diam\s+([\d.]+)\s+drift\s+([\d.]+)\s+errf\s+([\d.]+)"
                    r"\s+err\s+([\d.]+)(\s+CLAMPED)?")
HENT = re.compile(r"h\s+closed\s+([\d.]+)\s+open\(R\)\s+([\d.]+)")
BANNER = re.compile(r"chaos-run\s+unit ([A-Z])")


def load_logs(paths, complete=True, nphases=4):
    cells = []
    for run, path in enumerate(paths, start=1):
        try:
            raw = open(path, "rb").read().decode("utf-8", "ignore")
        except OSError as exc:
            sys.exit(f"cannot read {path}: {exc}")
        m = BANNER.search(raw)
        unit = m.group(1) if m else "?"
        cur = None
        for line in raw.splitlines():
            m = PH_HDR.search(line)
            if m:
                cur = dict(unit=unit, run=run, phase=int(m.group(1)),
                           g=float(m.group(2)), T=int(m.group(3)),
                           steps=int(m.group(4)), src=Path(path).name)
                cells.append(cur)
                continue
            if cur is None:
                continue
            m = SETTLED.search(line)
            if m:
                cur["cut"] = [float(m.group(i)) for i in range(1, 7)]
                continue
            m = METRIC.search(line)
            if m:
                cur["diam"], cur["drift"] = float(m.group(1)), float(m.group(2))
                cur["errf"], cur["err"] = float(m.group(3)), float(m.group(4))
                cur["clamped"] = bool(m.group(5))
                continue
            m = HENT.search(line)
            if m:
                cur["h_closed"], cur["h_open"] = float(m.group(1)), float(m.group(2))

    have = [c for c in cells if "cut" in c and "h_closed" in c]
    if not complete:
        return have
    # A resumed boot re-commits an earlier phase; only a log that saw every
    # phase is a clean picture of one run.
    by_run = {}
    for c in have:
        by_run.setdefault(c["run"], []).append(c)
    keep, dropped = [], []
    for run, cs in by_run.items():
        phases = {c["phase"] for c in cs}
        if phases == set(range(nphases)) and len(cs) == nphases:
            keep += cs
        else:
            dropped.append((cs[0]["src"], sorted(phases)))
    for src, phases in dropped:
        print(f"note: {src} is partial (phases {phases}), left out of the test",
              file=sys.stderr)
    return keep


# --------------------------------------------------------------- calibrate
def _synth(movement=0.0, drift=0.0, noise_cut=0.05, noise_d=0.002,
           runs=3, Ts=(1, 8, 64, 512), seed=7):
    """Cells with a known ground truth.  `movement` is the total L2 travel of the
    normalised cut across the whole T span; `drift` the total change of
    h_closed - h_open over the same span."""
    rng = random.Random(seed)
    base = (-0.55, 0.55, -0.50, 0.60, 0.25, 0.40)      # normalised units
    raw = (0.5, -0.4, 0.35, -0.5, 0.4, -0.3)           # a fixed travel direction
    nrm = math.sqrt(sum(x * x for x in raw))
    d = [x / nrm for x in raw]
    span = log2t(max(Ts))
    out = []
    for run in range(1, runs + 1):
        for T in Ts:
            x = log2t(T) / span
            v = [base[j] + movement * d[j] * x + rng.gauss(0, noise_cut)
                 for j in range(6)]
            dd = drift * x + rng.gauss(0, noise_d)
            out.append(dict(unit="A", run=run, T=T, nphase=len(Ts),
                            cut=[v[j] * HALF[j] for j in range(6)],
                            h_closed=1.10 + dd / 2, h_open=1.10 - dd / 2,
                            errf=0.01, err=0.01, g=0.05, diam=0.42, drift=0.03,
                            steps=1000, seed=0, code=[0, 0, 0, 0]))
    return out


def _synth_axes(mode, noise=0.05, runs=3, Ts=(1, 8, 64, 512), seed=11):
    """Cells whose middle/width structure is known by construction.

    mode='translate' -- both edges of every pair move together, so the width is
    invariant and the middle is free.  mode='breathe' -- the edges move apart,
    so the middle is invariant and the width is free.  A reference test that
    cannot tell those two apart is not measuring anything."""
    rng = random.Random(seed)
    out = []
    for run in range(1, runs + 1):
        for T in Ts:
            cut = list(SEED_CUT)
            for i in range(3):
                a, b = 2 * i, 2 * i + 1
                mid = (SEED_CUT[a] + SEED_CUT[a + 1]) / 2.0
                gap = (SEED_CUT[a + 1] - SEED_CUT[a]) / 2.0
                delta = rng.gauss(0, noise * HALF[a])
                if mode == "translate":
                    mid += delta
                else:
                    gap = abs(gap + delta)
                cut[a], cut[a + 1] = mid - gap, mid + gap
            out.append(dict(unit="A", run=run, T=T, nphase=len(Ts), cut=cut,
                            h_closed=1.10, h_open=1.10, errf=0.01, err=0.01,
                            g=0.05, diam=0.42, drift=0.03, steps=1000,
                            seed=0, code=[0, 0, 0, 0]))
    return out


def calibrate(seeds=30, b=250):
    """Grade the instrument: false positives first, then how big an effect the
    planned 3 runs x 4 phases can actually see."""
    ok = True

    def check(label, cond, detail):
        nonlocal ok
        ok &= bool(cond)
        print(f"  [{'PASS' if cond else 'FAIL'}] {label:34s} {detail}")

    print(f"calibration: {seeds} synthetic studies of 3 runs x 4 phases, "
          f"{b} permutations each\n")

    fp_q1 = sum(eta2(_synth(noise_cut=0.25, seed=s), b=b)[1] < 0.05
                for s in range(seeds)) / seeds
    fp_q3 = sum(slope_test(_synth(noise_d=0.010, seed=s), b=b)["p"] < 0.05
                for s in range(seeds)) / seeds
    check("Q1 false positives <= 10%", fp_q1 <= 0.10, f"{fp_q1:.0%}")
    check("Q3 false positives <= 10%", fp_q3 <= 0.10, f"{fp_q3:.0%}")

    print("\nQ1 power: cut travel across the span (units of a natural half-width)")
    p1 = {}
    for m in (0.05, 0.10, 0.20, 0.40, 0.80):
        p1[m] = sum(eta2(_synth(movement=m, seed=100 + s), b=b)[1] < 0.05
                    for s in range(seeds)) / seeds
        print(f"   travel {m:4.2f} -> detected {p1[m]:4.0%}")

    print("\nQ3 power: drift of h_closed - h_open across the span")
    p3 = {}
    drifts = (0.002, 0.005, 0.007, 0.015)
    for sd in (0.002, 0.005, 0.010, 0.020):
        for drift in drifts:
            p3[(sd, drift)] = sum(
                slope_test(_synth(drift=drift, noise_d=sd, seed=200 + s),
                           b=b)["p"] < 0.05 for s in range(seeds)) / seeds
        print(f"   sigma_d={sd:.3f}  " + "  ".join(
            f"{d:.3f}:{p3[(sd, d)]:4.0%}" for d in drifts))

    print()
    check("big cut travel is caught", p1[0.80] >= 0.80, f"{p1[0.80]:.0%} at 0.80")
    check("small cut travel is missed", p1[0.10] < 0.80, f"{p1[0.10]:.0%} at 0.10")
    check("0.007 drift caught when quiet", p3[(0.002, 0.007)] >= 0.80,
          f"{p3[(0.002, 0.007)]:.0%} at sigma 0.002")
    check("0.007 drift missed when loud", p3[(0.020, 0.007)] < 0.80,
          f"{p3[(0.020, 0.007)]:.0%} at sigma 0.020")
    check("power falls as noise rises",
          p3[(0.002, 0.007)] > p3[(0.020, 0.007)],
          f"{p3[(0.002, 0.007)]:.0%} -> {p3[(0.020, 0.007)]:.0%}")
    print("\nreference test: can it tell a translating pair from a breathing one?")
    tr = reference(_synth_axes("translate", seed=11))
    br = reference(_synth_axes("breathe", seed=12))
    print("   translate: " + "  ".join(f"{n} {tr[n]['held']}@"
                                       f"{tr[n]['alpha']:.0f}'" for n in AXES))
    print("   breathe:   " + "  ".join(f"{n} {br[n]['held']}@"
                                       f"{br[n]['alpha']:.0f}'" for n in AXES))
    check("translation -> width held", all(tr[n]["held"] == "gap" for n in AXES),
          "every axis reads 'gap'")
    check("breathing -> middle held", all(br[n]["held"] == "mid" for n in AXES),
          "every axis reads 'mid'")
    check("cloud angle separates them",
          all(tr[n]["alpha"] < 20 for n in AXES)
          and all(br[n]["alpha"] > 70 for n in AXES),
          f"{tr['x']['alpha']:.0f} deg vs {br['x']['alpha']:.0f} deg")
    check("width test does not invent a shift",
          all(abs(tr[n]["shift"]) < 0.05 for n in AXES),
          "seeded middle is reproduced")
    quiet = reference(_synth_axes("translate", noise=0.005, seed=13))
    check("quiet data -> nothing called free",
          all(max(quiet[n]["sd_mid"], quiet[n]["sd_gap"]) <= 0.02 for n in AXES),
          "0.005 noise stays under the 0.02 cut-off")

    print("\n" + ("calibration OK" if ok else "CALIBRATION FAILED"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--partial", action="store_true",
                    help="also keep logs that saw only some phases")
    ap.add_argument("--phases", type=int, default=4,
                    help="phases a complete run has (bench_main.c PHASE_N)")
    ap.add_argument("--target", type=float, default=0.007,
                    help="entropy drift you want to be able to see")
    ap.add_argument("--run", type=int, action="append", metavar="N",
                    help="keep only cells of run N (repeatable).  mem.bin is "
                         "append-only, so after a seeded boot the file holds "
                         "old runs too and their cells would dilute the mean")
    ap.add_argument("--last", type=int, metavar="N",
                    help="keep only the N most recently appended cells")
    args = ap.parse_args()
    if args.calibrate:
        return calibrate()
    if not args.paths:
        ap.error("give mem.bin files, monitor logs, or --calibrate")

    logs = [p for p in args.paths if p.endswith((".log", ".txt"))]
    cells = []
    for p in (p for p in args.paths if p not in logs):
        got, dead = mem_dump.load(p)
        if not got:
            sys.exit(f"no valid cells in {p} ({dead} dead slots)")
        cells += got
    if logs:
        cells += load_logs(logs, complete=not args.partial, nphases=args.phases)
    if not cells:
        sys.exit("nothing parsed -- no committed phase verdicts in the given files")

    if args.run or args.last:
        before = len(cells)
        if args.run:
            keep = set(args.run)
            cells = [c for c in cells if c["run"] in keep]
        if args.last:
            cells = cells[-args.last:]
        if not cells:
            sys.exit(f"the filter kept no cells (had {before}); "
                     "check --run / --last")
        print(f"filter: {len(cells)} of {before} cells kept"
              + (f", runs {sorted(set(args.run))}" if args.run else "")
              + (f", last {args.last}" if args.last else ""))

    for u in sorted({c["unit"] for c in cells}):
        print(f"\n================ unit {u} ================")
        report([c for c in cells if c["unit"] == u], args.target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
