#!/usr/bin/env python3
"""long_report.py -- summarise a long coupled run from the serial logs.

Why a dedicated tool: the thing that goes wrong in a long run is not the mean,
it is the tail.  A run can hold resid = 1e-5 for 50 minutes and then lose lock
once, or the link can go quiet while resid still reads small (a frozen peer
looks exactly like a locked one).  Picking `tail -3` off the log hides both.

So this reports, per board:
  * how much of the run was actually locked      (resid < 1e-3)
  * the worst resid in each quarter of the run   (did it drift?)
  * delivery rate and gap rate                   (did the wire hold?)
  * the engine-side lag histogram                (was the peer ever stale?)

Usage:
    python3 tools/long_report.py data/m2b_2026-11-11/long_A.log [long_B.log ...]

Exit code: 0 if every board stayed locked and the link stayed clean,
1 otherwise.  Prints why.
"""
import os
import re
import sys

# "I (65958) run:   coupled pair: g=0.50 resid=1.195e-05 peer=live"
RE_PAIR = re.compile(
    r"I \((\d+)\)\s+run:\s+coupled pair: g=([\d.]+) resid=([\d.eE+-]+) peer=(\w+)")
# "I (76053) run:   link: sent=158229 got=156659 rej=1 gap=25 age=31238us max=150651us
#  ivavg=450us ivp50<0.8ms ivslow=23/89679"
RE_LINK = re.compile(
    r"I \((\d+)\)\s+run:\s+link: sent=(\d+) got=(\d+) rej=(\d+) gap=(\d+) "
    r"age=(-?\d+)us max=(\d+)us(?: ivavg=(\d+)us ivp50<(\S+) ivslow=(\d+)/(\d+))?")

LOCKED_BELOW = 1e-3      # resid below this counts as "one flow"
GAP_RATE_MAX = 1.0       # percent; >1% of frames skipped is a wire problem


def parse(path):
    pairs, links = [], []
    with open(path, "r", errors="replace") as fh:
        for line in fh:
            m = RE_PAIR.search(line)
            if m:
                pairs.append((int(m.group(1)) / 1000.0, float(m.group(2)),
                              float(m.group(3)), m.group(4)))
                continue
            m = RE_LINK.search(line)
            if m:
                links.append({
                    "t": int(m.group(1)) / 1000.0,   # ESP_LOG stamps are ms
                    "sent": int(m.group(2)), "got": int(m.group(3)),
                    "rej": int(m.group(4)), "gap": int(m.group(5)),
                    "age": int(m.group(6)), "agemax": int(m.group(7)),
                    "ivavg": int(m.group(8)) if m.group(8) else None,
                    "ivp50": m.group(9),
                    "ivslow": int(m.group(10)) if m.group(10) else None,
                    "ivn": int(m.group(11)) if m.group(11) else None,
                })
    return pairs, links


def quarter_delivery(links):
    """Delivery rate per quarter of the run.

    A single end-to-end number is misleading: the first quarter contains the
    window before the peer booted, so `sent` already counts frames that had no
    receiver yet.  If the per-quarter numbers climb toward 100%, the shortfall
    was the boot window; if they stay flat, the wire is really dropping frames.
    """
    if len(links) < 8:
        return []
    k = max(1, len(links) // 4)
    out = []
    for i in range(0, len(links), k):
        seg = links[i:i + k]
        if len(seg) < 2:
            continue
        ds = seg[-1]["sent"] - seg[0]["sent"]
        dg = seg[-1]["got"] - seg[0]["got"]
        if ds > 0:
            # NOTE: this is one board's own got/sent, not A.sent vs B.got.
            # The two counters are sampled at slightly different instants and
            # the peers are not perfectly rate-matched, so the ratio can drift
            # a hair above 100%.  Clamp instead of printing 100.13%, which
            # would get quoted as if it meant something.
            out.append(min(100.0, 100.0 * dg / ds))
    return out


def quarters(values):
    if not values:
        return []
    k = max(1, len(values) // 4)
    return [max(values[i:i + k]) for i in range(0, len(values), k)]


def sidecar_note(path):
    """One line from `<log>.rec`: what the *recorder* says about its own liveness.

    The log alone cannot tell "the board went quiet" from "the host stopped
    reading".  The sidecar can, because the reader writes it: heartbeats that
    keep ticking through a hole in the data mean the hole was the board's or the
    wire's, not the recorder's.  Silence in both is a host suspend.
    """
    try:
        text = open(path + ".rec").read()
    except OSError:
        return ""
    summ = [l for l in text.splitlines() if l.startswith("# SUMMARY")]
    if not summ:
        return "  recorder     : .rec sidecar present but unfinished"
    f = dict(kv.split("=", 1) for kv in summ[-1][10:].split())
    line = (f"  recorder     : host suspend {float(f.get('suspend_s', 0)):.1f} s, "
            f"longest data hole {float(f.get('max_data_age_s', 0)):.1f} s, "
            f"{f.get('reopens', '?')} attach(es), {int(f.get('bytes', 0))} B")
    if float(f.get("suspend_s", 0)) > 0:
        line += "   !! host slept -- not continuous"
    return line


def report(path):
    pairs, links = parse(path)
    name = path.rsplit("/", 1)[-1]
    print("=" * 68)
    print(f"{name}")

    if not pairs:
        print("  no `coupled pair` lines -- wrong file, or the run never started")
        return False

    resid = [p[2] for p in pairs]
    locked = sum(1 for r in resid if r < LOCKED_BELOW)
    span = pairs[-1][0] - pairs[0][0]

    print(f"  samples      : {len(pairs)} over {span:.0f} s "
          f"({span / 60.0:.1f} min)")

    # The USB capture can die (loose cable, host sleep) while the boards keep
    # running.  "101 samples over 56 min" then silently skips the dead window,
    # which is worse than no summary at all: it reads as continuous coverage.
    # Report the hole and the real coverage instead.
    holes = [b[0] - a[0] for a, b in zip(pairs, pairs[1:]) if b[0] - a[0] > 60]
    if holes:
        dead = sum(holes)
        print(f"  !! capture hole: {len(holes)} gap(s) > 60 s, longest "
              f"{max(holes):.0f} s ({max(holes) / 60.0:.1f} min)")
        print(f"     samples cover {100.0 * (1.0 - dead / span):.1f}% of the "
              f"span ({len(pairs)} points, boards kept running)")
    else:
        # No hole means the "continuous" claim is allowed -- say the thing that
        # makes it checkable (worst interval, sample count) instead of silence.
        worst = max((b[0] - a[0] for a, b in zip(pairs, pairs[1:])), default=0.0)
        print(f"  coverage     : no hole > 60 s, {len(pairs)} points, longest "
              f"sample interval {worst:.1f} s")
    note = sidecar_note(path)
    if note:
        print(note)

    print(f"  g            : {pairs[-1][1]:.2f}")
    print(f"  resid min/med/max : {min(resid):.3e} / "
          f"{sorted(resid)[len(resid) // 2]:.3e} / {max(resid):.3e}")
    print(f"  locked       : {locked}/{len(resid)} "
          f"= {100.0 * locked / len(resid):.2f}%  (resid < {LOCKED_BELOW:.0e})")

    q = quarters(resid)
    print("  worst resid per quarter: "
          + "  ".join(f"{x:.2e}" for x in q))

    # did the tail get worse than the head?  that is drift, not noise.
    if len(q) >= 2:
        drift = q[-1] / q[0] if q[0] > 0 else float("inf")
        print(f"  last/first quarter ratio : {drift:.2f}x"
              + ("   <-- DRIFT" if drift > 10 else ""))

    ok = locked == len(resid)

    if links:
        first, last = links[0], links[-1]
        d_sent = last["sent"] - first["sent"]
        d_got = last["got"] - first["got"]
        d_gap = last["gap"] - first["gap"]
        d_rej = last["rej"] - first["rej"]
        deliv = 100.0 * d_got / d_sent if d_sent else 0.0
        gapr = 100.0 * d_gap / d_got if d_got else 0.0

        print(f"  frames       : sent={d_sent} got={d_got} "
              f"({deliv:.2f}% delivered) rej={d_rej} gap={d_gap} ({gapr:.3f}%)")
        qd = quarter_delivery(links)
        if qd:
            # Deliberately no auto-interpretation here.  A flat profile means
            # steady loss, a rising one means the peer booted late, but the
            # numbers alone cannot tell those apart from the reporter stalls
            # reported below -- so print the series and let the note below
            # carry the explanation.
            print("  delivery per quarter: "
                  + "  ".join(f"{x:.2f}%" for x in qd))
        print(f"  age (reporter view, biased high): "
              f"last={last['age']}us max={last['agemax']}us")

        if last["ivavg"] is not None:
            print(f"  engine-side lag : mean={last['ivavg']}us "
                  f"median_bucket<{last['ivp50']} "
                  f"slow(>5ms)={last['ivslow']}/{last['ivn']}")

        if deliv < 99.0:
            print(f"  !! delivery {deliv:.2f}% < 99% -- link is dropping frames")
            # Distinguish "the wire loses frames" from "the reporter stalls the
            # engine and the UART ring overflows".  A stall shows up twice: as
            # a long poll interval (>5ms bucket) and as one big seq jump, so the
            # two counts land in the same ballpark.  Real wire loss (bad cable,
            # baud mismatch) scatters single frames and does NOT correlate with
            # the slow-poll count.
            self_pollution = False
            if last["ivslow"] and d_gap:
                per_skip = last["ivslow"] / float(d_gap)
                if 0.5 <= per_skip <= 8.0:
                    self_pollution = True
                    print(f"     note: {last['ivslow']} slow polls / {d_gap} "
                          f"seq skips = {per_skip:.1f} per skip"
                          "  -> reporter stalls, not wire loss")
            if not self_pollution:
                # a flat shortfall with no stall signature means frames really
                # vanished: that is a wire/baud problem and fails the run.
                ok = False
        if gapr > GAP_RATE_MAX:
            print(f"  !! gap rate {gapr:.2f}% > {GAP_RATE_MAX:.0%} -- wire problem")
            ok = False

    # a locked reading with no frames moving is a frozen link, not coupling.
    if links and links[-1]["got"] == links[0]["got"]:
        print("  !! `got` never advanced -- peer is stale, resid is meaningless")
        ok = False

    return ok


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2

    all_ok = True
    for path in argv[1:]:
        try:
            all_ok &= report(path)
        except FileNotFoundError:
            print(f"{path}: not found")
            all_ok = False

    print("=" * 68)
    print("VERDICT:", "locked for the whole run" if all_ok else "see warnings above")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
