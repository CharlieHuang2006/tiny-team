"""Close out the M2a 40-run campaign: one command, every acceptance check.

The point is not convenience.  After 3.8 h the result is a 5 MB binary plus a
long UART log, and the checks that actually decide whether the campaign is
usable -- chain intact, every cell paired to its phase boundary, nothing
silently dropped -- are exactly the ones that are easy to skip by hand at the
end of a long run.

usage: m2a_closeout.py STICK_DIR UART_LOG OUT_DIR

Exit code 0 only if every hard check passes; each failure is named, not summed
into a single "FAIL", because the fixes are different.
"""
import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DUMP = os.path.join(HERE, "mem_dump.py")


def find_segment(root):
    """The ledger lives in <stick>/chaos/MEM.BIN on this board."""
    for rel in ("chaos/MEM.BIN", "chaos/mem.bin", "MEM.BIN", "mem.bin"):
        p = os.path.join(root, rel)
        if os.path.isfile(p):
            return p
    raise SystemExit(f"no ledger segment under {root}")


def dump(*args):
    r = subprocess.run([sys.executable, DUMP, *args],
                       capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def read_uart(path):
    """The board's own account of the campaign, from the UART log."""
    stats = {
        "autorun": [],        # run numbers the board announced on its own
        "remembered": [],     # (run, phase) the board says it wrote to the stick
        "offline": 0,         # stick removed mid-campaign
        "nvs_only": 0,        # cells that never reached the stick
        "panic": 0,
        "ledger_ahead": 0,
        "resuming": [],       # (run, phase) recovered after a reset
        "write_failed": 0,
    }

    with open(path, "rb") as f:
        raw = f.read()

    # The log is raw bytes with ANSI colour codes and occasional binary noise
    # from the ROM loader; decode leniently and drop the escapes.
    text = raw.decode("utf-8", "replace")
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)

    for line in text.splitlines():
        m = re.search(r"autorun: run (\d+)/unbounded", line)
        if m:
            stats["autorun"].append(int(m.group(1)))
        m = re.search(r"remembered run (\d+) ph (\d+)", line)
        if m:
            stats["remembered"].append((int(m.group(1)), int(m.group(2))))
        m = re.search(r"resuming run (\d+) at phase (\d+)", line)
        if m:
            stats["resuming"].append((int(m.group(1)), int(m.group(2))))
        if "memory offline" in line:
            stats["offline"] += 1
        if "kept in NVS only" in line:
            stats["nvs_only"] += 1
        if "ledger ahead of nvs" in line:
            stats["ledger_ahead"] += 1
        if "write failed" in line:
            stats["write_failed"] += 1
        if re.search(r"panic|Guru Meditation|abort\(\)|assert failed", line):
            stats["panic"] += 1

    return stats



def parse_pairs(out):
    """--pair prints either a match or an explicit 'no boundary'."""
    paired, orphan = [], []
    for line in out.splitlines():
        m = re.match(r"run\s+(\d+) ph\s+(\d+)\s+cell k=\s*(\d+)\s+boundary ph=\s*(\d+)\s+dt=\s*([-\d.]+)s", line)
        if m:
            paired.append((int(m.group(1)), int(m.group(2)), int(m.group(3)),
                           int(m.group(4)), float(m.group(5))))
            continue
        m = re.match(r"no boundary\s+cell k=\s*(\d+) run=(\d+) ph=(\d+)", line)
        if m:
            orphan.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
    return paired, orphan


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)

    stick, uart_path, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)

    seg = find_segment(stick)
    fails = []

    print(f"segment {seg}  ({os.path.getsize(seg)} bytes)")
    print(f"uart    {uart_path}  ({os.path.getsize(uart_path)} bytes)")

    # ---- chain: the only thing that makes tampering detectable ----------
    rc, out, err = dump(seg, "--verify-chain")
    print("\n== chain ==")
    print(out.strip() or err.strip())
    if rc != 0:
        fails.append("chain BROKEN -- the log cannot be trusted; fix the write "
                     "order before analysing anything")

    # ---- artefacts ------------------------------------------------------
    rc, ev_out, _ = dump(seg, "--events")
    with open(os.path.join(out_dir, "events.txt"), "w") as f:
        f.write(ev_out)

    rc, pair_out, _ = dump(seg, "--pair")
    with open(os.path.join(out_dir, "pair.txt"), "w") as f:
        f.write(pair_out)

    rc, csv_out, _ = dump(seg, "--csv")
    with open(os.path.join(out_dir, "cells.csv"), "w") as f:
        f.write(csv_out)

    paired, orphan = parse_pairs(pair_out)
    kinds = {}
    for line in ev_out.splitlines():
        m = re.match(r"\s*\d+\s+\d+\s+(\w+)", line)
        if m:
            kinds[m.group(1)] = kinds.get(m.group(1), 0) + 1

    print("\n== records ==")
    if not kinds:
        print("  no EVNT records -- every cell predates the boundary writer")
    for k in sorted(kinds):
        print(f"  {k:<10} {kinds[k]}")

    print("\n== pairing ==")
    print(f"  cell paired to its phase boundary : {len(paired)}")
    print(f"  cell with no boundary             : {len(orphan)}")
    if orphan:
        worst = min(o[0] for o in orphan)
        print(f"  earliest orphan k={worst} -- if this falls inside the "
              f"campaign, a boundary EVNT is being lost")
        fails.append(f"{len(orphan)} cell(s) have no phase boundary")

    # A cell that ran far longer than its phase means the phase was re-entered
    # after a reset, which duplicates work -- the exact failure the ledger
    # takeover is supposed to prevent.
    for p in paired:
        if p[4] > 400:
            print(f"  suspicious duration run {p[0]} ph {p[1]}: {p[4]:.1f}s")
            fails.append("a phase ran far longer than its configured length")

    # ---- the board's own account ---------------------------------------
    st = read_uart(uart_path)
    print("\n== uart ==")
    print(f"  autorun announcements : {len(st['autorun'])}")
    print(f"  cells written         : {len(st['remembered'])}")
    print(f"  stick removed         : {st['offline']}")
    print(f"  kept in NVS only      : {st['nvs_only']}")
    print(f"  write failed          : {st['write_failed']}")
    print(f"  ledger ahead of nvs   : {st['ledger_ahead']}")
    print(f"  resets mid-campaign   : {len(st['resuming'])}")
    print(f"  panic / assert        : {st['panic']}")

    if st["panic"]:
        fails.append("the board panicked -- the campaign numbers are not usable")

    print("\n== cross-check ==")
    on_stick = {(p[0], p[1]) for p in paired}
    missing = [c for c in st["remembered"] if c not in on_stick]
    print(f"  cells the board says it wrote : {len(st['remembered'])}")
    print(f"  cells actually on the stick   : {len(on_stick)}")
    if missing:
        print(f"  MISSING (board wrote, stick lacks): {missing[:10]}")
        fails.append(f"{len(missing)} cell(s) the board reported are not on the stick")
    else:
        print("  every cell the board logged is on the stick")

    runs = sorted({p[0] for p in paired} | {o[1] for o in orphan})
    if runs:
        gaps = [r for r in range(runs[0], runs[-1] + 1) if r not in runs]
        print(f"\n== runs ==\n  {runs[0]}..{runs[-1]}  ({len(runs)} runs)")
        if gaps:
            # A gap is a run whose cells all landed before the EVNT writer
            # existed, or were lost to a stick removal.  Report, never hide.
            print(f"  runs with no cell on the stick: {gaps}")

    # ---- README ---------------------------------------------------------
    with open(os.path.join(out_dir, "README.md"), "w") as f:
        f.write("# M2a campaign\n\n")
        f.write(f"- segment: `{os.path.basename(seg)}` "
                f"({os.path.getsize(seg)} bytes)\n")
        f.write(f"- sha256(segment): `{sha256(seg)}`\n")
        f.write(f"- sha256(uart): `{sha256(uart_path)}`\n")
        if runs:
            f.write(f"- runs on stick: {runs[0]}..{runs[-1]} ({len(runs)})\n")
        else:
            f.write("- runs on stick: none\n")
        f.write(f"- cells paired: {len(paired)}, orphan: {len(orphan)}\n")
        f.write(f"- board-reported cells: {len(st['remembered'])}, "
                f"stick removals: {st['offline']}, "
                f"kept-in-NVS-only: {st['nvs_only']}\n")
        f.write(f"- resets during campaign: {len(st['resuming'])} "
                f"{st['resuming']}\n")
        f.write(f"- panics: {st['panic']}\n")
        f.write("\n## failures\n\n")
        if fails:
            for x in fails:
                f.write(f"- {x}\n")
        else:
            f.write("none\n")

    print("\n== verdict ==")
    if fails:
        for x in fails:
            print(f"  FAIL  {x}")
        print(f"\nartefacts in {out_dir}")
        return 1

    print("  all hard checks passed")
    print(f"\nartefacts in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

