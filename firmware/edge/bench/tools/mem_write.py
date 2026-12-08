#!/usr/bin/env python3
"""Forge one record into <stick>/chaos/mem.bin so the next boot starts phase 0
from a partition this Mac chose, instead of from the one the last run
converged to.

Why this exists
---------------
usb_mem_recall() hands back the valid record with the lowest errf above zero
(main/usb_mem.c, scan_locked).  That is the only lever there is: the system
cannot be asked for a named record, so a perturbation has to be expressed as
"here is the partition, and here is the score it got".  The score is a CLAIM;
the run's own errf at the end of phase 0 is the check on it, and that is what
makes the experiment falsifiable instead of decorative:

    forged middle -> phase 0 -> the cut either walks back to the old middle
    (the loop holds that reference) or stays where this file put it (the old
    middle was only ever inherited, never converged).

Only phase 0 is ever seeded (bench_main.c, cell_begin), so the rest of the
matrix is untouched and a seeded run is still a valid row.

Two knobs, and the contrast between them is the measurement:

  --shift z:+0.6   move the middle by 0.6 half-widths, width unchanged
  --scale z:+0.6   grow the width by 60%, middle unchanged

If the width is the invariant and the middle is a coordinate, the first is
accepted and the second is undone.  Same magnitude, different fate: a claim
no single-number test can make.

Examples
--------
  ./mem_write.py mem.bin --out /tmp/pert.bin --shift z:+0.6 --dry-run
  ./mem_write.py mem.bin --in-place --shift z:+0.6
  ./mem_write.py mem.bin --in-place --pick 2 --shift x:-0.5 --errf 0.0004

Records are written with the firmware's CRC convention only (CRC-32/ISO-HDLC,
i.e. zlib.crc32 -- see mem_dump.py).  The other convention is a torn write to
the ESP and is skipped in silence, so a wrong choice here would look like a
successful experiment that changed nothing.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mem_dump  # noqa: E402  (same directory, one definition of the layout)

# cut_t half-widths, bench_main.c -- the unit every delta here is quoted in.
HALF = (8.0, 8.0, 8.0, 8.0, 6.0, 6.0)
AXIS_IDX = {"x": 0, "y": 2, "z": 4}   # index within cut[6], not in the record
CUT_AT = 13          # offsetof(mem_cell_t, cut) in CELL's field list
FORGE_RUN = 99      # marker: "run 99" in the log means this tool did it

# cut_t limits, bench_main.c:408-413.  A perturbation that starts outside one
# of these is snapped on the first step, so the run would measure the clamp
# instead of the basin.  Refuse rather than waste the boot.
CLAMP = ((-25.0, -0.5), (0.5, 25.0),     # xlo, xhi
         (-25.0, -0.5), (0.5, 25.0),     # ylo, yhi
         (2.0, 25.0), (15.0, 45.0))      # zlo, zhi


def die(msg):
    sys.exit(f"mem_write: {msg}")


def slots(raw):
    """Every firmware-valid 128-byte record, as (offset, fields)."""
    out = []
    for off in range(0, len(raw) - 127, 128):
        f = list(mem_dump.CELL.unpack_from(raw, off))
        if f[0] != mem_dump.MAGIC:
            continue
        if f[22] != mem_dump.fw_crc(raw[off:off + mem_dump.CRC_AT]):
            continue
        out.append((off, f))
    return out


def pick(cells, how):
    """-> (index in cells, offset, fields), using scan_locked()'s own rule."""
    if how == "best":
        cand = [(i, o, f) for i, (o, f) in enumerate(cells) if f[11] > 0.0]
        if not cand:
            die("no record has errf > 0, so nothing would ever be recalled; "
                "use --pick last and an explicit --errf")
        return min(cand, key=lambda c: c[2][11])
    if how == "last":
        i = len(cells) - 1
        return i, cells[i][0], cells[i][1]
    try:
        i = int(how)
        return i, cells[i][0], cells[i][1]
    except (ValueError, IndexError):
        die(f"--pick must be best, last or 0..{len(cells) - 1}")


def parse_op(spec):
    if ":" not in spec:
        die(f"expected AXIS:DELTA, got {spec!r}")
    axis, _, val = spec.partition(":")
    if axis not in AXIS_IDX:
        die(f"axis must be x, y or z, got {axis!r}")
    try:
        return AXIS_IDX[axis], float(val), axis
    except ValueError:
        die(f"delta must be a number, got {val!r}")


def clamp_room(f, a):
    """How far both bounds of cut-axis a may travel together, in raw units."""
    lo, hi = CUT_AT + a, CUT_AT + a + 1
    return (max(CLAMP[a][0] - f[lo], CLAMP[a + 1][0] - f[hi]),
            min(CLAMP[a][1] - f[lo], CLAMP[a + 1][1] - f[hi]))



def main():
    ap = argparse.ArgumentParser(
        description="forge one mem_cell_t so the next boot starts there")
    ap.add_argument("path", help="the mem.bin already on the stick")
    ap.add_argument("--out", help="write here (or use --in-place)")
    ap.add_argument("--in-place", action="store_true",
                    help="append to the source file, as the ESP would")
    ap.add_argument("--pick", default="best",
                    help="best (lowest errf, what ESP recalls), last, or N")
    ap.add_argument("--shift", metavar="AXIS:DELTA",
                    help="move the middle by DELTA half-widths, keep width")
    ap.add_argument("--scale", metavar="AXIS:DELTA",
                    help="grow the width by DELTA (0.6 = +60%%), keep middle")
    ap.add_argument("--errf", type=float,
                    help="score to claim (default: half the current best)")
    ap.add_argument("--run", type=int, default=FORGE_RUN,
                    help=f"run number to stamp (default {FORGE_RUN}, a mark)")
    ap.add_argument("--wipe", action="store_true",
                    help="keep only the forged record, drop the history")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="overwrite an existing --out, or allow --in-place")
    args = ap.parse_args()

    if not args.shift and not args.scale:
        die("nothing to perturb: give --shift and/or --scale")

    try:
        raw = open(args.path, "rb").read()
    except OSError as exc:
        die(f"cannot read {args.path}: {exc}")
    if len(raw) % 128:
        print(f"note: {len(raw) % 128} trailing bytes (torn last write)",
              file=sys.stderr)
    cells = slots(raw)
    if not cells:
        die(f"no firmware-valid records in {args.path}")

    idx, off, src = pick(cells, args.pick)
    f = list(src)

    report = []
    for spec, kind in ((args.shift, "shift"), (args.scale, "scale")):
        if not spec:
            continue
        a, delta, name = parse_op(spec)
        h = HALF[a]
        lo, hi = CUT_AT + a, CUT_AT + a + 1
        mid = (f[lo] + f[hi]) / 2.0
        gap = (f[hi] - f[lo]) / 2.0
        if kind == "shift":
            need = delta * h
            room = clamp_room(f, a)
            if not room[0] <= need <= room[1]:
                die(f"{name}: {delta:+.3f} half-widths = {need:+.3f} raw is "
                    f"outside the clamp; room is {room[0] / h:+.3f}.."
                    f"{room[1] / h:+.3f} half-widths (bench_main.c:408-413)")
            mid += need
        else:
            gap *= (1.0 + delta)
            if gap <= 0.0:
                die(f"{name}: {delta:+.3f} collapses the width")
        f[lo], f[hi] = mid - gap, mid + gap
        room = clamp_room(f, a)
        if room[0] > 1e-6 or room[1] < -1e-6:
            die(f"{name}: that lands outside the clamp; use a smaller delta")
        report.append((kind, name, delta,
                       mid - (src[lo] + src[hi]) / 2.0,
                       gap - (src[hi] - src[lo]) / 2.0))

    best = min((c[1][11] for c in cells if c[1][11] > 0.0), default=0.0)
    errf = args.errf if args.errf is not None else max(1e-4, best * 0.5)
    if errf <= 0.0:
        die("--errf must be > 0: scan_locked() ignores errf <= 0, so a record "
            "with it is never recalled")

    f[4] = args.run
    f[7] = (f[7] & 0xFF00) | 1        # seed = 1: this cell claims a spring
    f[11] = errf
    f[23] = bytes((ord("F"), 0, 0, 0))  # 'F' -> mem_dump prints water F/0/0
    f[22] = 0
    f[22] = mem_dump.fw_crc(mem_dump.CELL.pack(*f)[:mem_dump.CRC_AT])
    rec = mem_dump.CELL.pack(*f)

    shadowed = [c[1][11] for c in cells if 0.0 < c[1][11] < errf]
    verdict = ("would LOSE: %d record(s) score lower" % len(shadowed)
               if shadowed else "wins: lowest errf on the stick")

    print(f"source   {args.path}: {len(cells)} valid records, picked #{idx} "
          f"(run {src[4]} ph {src[3]} T={src[6]} errf={src[11]:.4f})")
    for kind, name, delta, dm, dg in report:
        print(f"{kind:8} {name} {delta:+.3f} half-widths -> "
              f"middle {dm:+.3f}, width {dg:+.3f} raw")
    print("forged   run %d ph 0 T=%d errf=%.4f  cut %s"
          % (args.run, src[6], errf,
             " ".join(f"{v:7.2f}" for v in f[13:19])))
    print(f"recall   {verdict}")

    if args.in_place:
        if not args.force:
            die("--in-place rewrites the stick's only record of truth; "
                "add --force")
        out = args.path
    elif args.out:
        out = args.out
        if Path(out).exists() and not args.force:
            die(f"{out} exists; add --force to replace it")
    else:
        die("give --out or --in-place")

    if args.dry_run:
        print(f"dry run: nothing written (would go to {out})")
        return

    if args.in_place:
        # A torn tail would leave the new record straddling two slots, i.e. a
        # record the ESP cannot read.  The tear is already garbage, so cut back
        # to the last whole slot and append there -- exactly what the board
        # would have done had it survived the write.
        base = raw[:len(raw) - len(raw) % 128]
        payload = (b"" if args.wipe else base) + rec
    else:
        keep = [] if args.wipe else [raw[o:o + 128] for o, _ in cells]
        payload = b"".join(keep) + rec

    Path(out).write_bytes(payload)
    ref = list(mem_dump.CELL.unpack(rec))
    check = slots(Path(out).read_bytes())
    if not check or list(check[-1][1]) != ref:
        die(f"wrote {out} but it does not read back under the firmware CRC: "
            "refusing to hand over a file the ESP would skip")
    print(f"written  {out}: {len(payload) // 128} records, strict read-back")
    print("next     boot with this stick.  Phase 0 of the new run starts at "
          f"the forged cut;\n         'run {args.run}' in the log is this "
          "tool's mark, and the width should not move.")


if __name__ == "__main__":
    main()

