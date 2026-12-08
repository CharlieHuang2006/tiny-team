"""Read a `run:` UART log and say whether the two engines actually stayed up.

This is the cheap check that the expensive checks cannot be trusted without.
A two-hour run produces a log whose interesting content is a single number
climbing -- and the ways that number lies are all quiet:

  * it can stop climbing while the log keeps printing (the reporter is alive,
    the engine is not);
  * it can climb past 2^32 and wrap, which reads as a sudden drop and gets
    dismissed as a display glitch;
  * the two engines can drift apart at a *constant* rate, which is not a bug
    in either of them and is exactly the thing a coupling experiment must
    measure before it can claim anything.

So the report is rates and drift, not totals, and each segment is checked
separately: a run that was healthy for 100 minutes and dead for the last 10
must not average out to "fine".

usage: steps_report.py UART_LOG

Exit code 0 if the log is internally consistent, 1 if some check failed.
Nothing here is a judgement about the physics; that is the next stage's job.
"""
import re
import sys

# The reporter's line.  Anchored on the prefix because the log also carries
# boot noise, ANSI colour and, occasionally, binary from the ROM loader.
LINE = re.compile(r"I \((\d+)\) run:\s+L n=(\d+) blk=(\d+)\s+R n=(\d+) blk=(\d+)")


def load(path):
    with open(path, "rb") as f:
        raw = f.read().decode("utf-8", "replace")
    raw = re.sub(r"\x1b\[[0-9;]*m", "", raw)
    return [(int(a), int(b), int(c), int(d), int(e))
            for a, b, c, d, e in LINE.findall(raw)]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__.strip().splitlines()[-2])

    rows = load(sys.argv[1])

    if not rows:
        print("no run: lines -- wrong log, or the reporter never started")
        return 1

    fails = []

    t0, L0, bl0, R0, br0 = rows[0]
    t1, L1, bl1, R1, br1 = rows[-1]
    span = (t1 - t0) / 1000.0

    print(f"samples   : {len(rows)}")
    print(f"duration  : {span:.0f} s = {span / 3600.0:.2f} h")

    if span <= 0:
        fails.append("timestamps do not advance")

    lr = (L1 - L0) / span if span > 0 else 0.0
    rr = (R1 - R0) / span if span > 0 else 0.0

    print(f"L         : {L1} steps, {lr:.0f} steps/s")
    print(f"R         : {R1} steps, {rr:.0f} steps/s")
    print(f"R-L drift : {R1 - L1} steps ({(R1 - L1) * 100.0 / L1:.2f}%)")
    print(f"blocks    : L={bl1} R={br1} (diff {br1 - bl1})")

    # A wrap is invisible in the total but obvious step to step.
    for i in range(len(rows) - 1):
        if rows[i + 1][1] < rows[i][1] or rows[i + 1][3] < rows[i][3]:
            fails.append(f"step counter went backwards at t={rows[i][0]} ms "
                         f"(wrapped, reseeded or reset)")
            break

    # Segments, because an average hides a stall.  The threshold is deliberately
    # in time, not in samples: the reporter's period is not guaranteed.
    seg = [rows[0]]
    for r in rows[1:]:
        if r[0] - seg[-1][0] > 1200000:
            seg.append(r)
    seg.append(rows[-1])

    print("\nrate by segment (~20 min):")
    for a, b in zip(seg, seg[1:]):
        d = (b[0] - a[0]) / 1000.0
        if d < 1.0:
            continue
        lseg = (b[1] - a[1]) / d
        rseg = (b[3] - a[3]) / d
        # 10% is generous: the point is to catch a stall, not to police jitter.
        bad = ""
        if lseg < lr * 0.9 or rseg < rr * 0.9:
            bad = "   <-- slower than average"
            fails.append(f"engine stalled near t={a[0] / 1000.0:.0f}s")
        print(f"  t={a[0] / 1000.0:6.0f}s  L {lseg:8.0f}/s  R {rseg:8.0f}/s"
              f"  drift {(b[3] - a[3]) - (b[1] - a[1]):+d}{bad}")

    # Drift that grows linearly is a clock ratio; drift that jumps is an event.
    # Reporting the per-segment drift above is what makes that distinction
    # visible, so no threshold is imposed here.

    print("\nverdict:")
    if fails:
        for f in fails:
            print(f"  FAIL  {f}")
        return 1

    print("  counters monotonic, no segment stalled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
