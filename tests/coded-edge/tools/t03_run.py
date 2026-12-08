#!/usr/bin/env python3
"""Run one T-03 benchmark in short batches, resetting the mesh between them.

Why this exists
---------------
On this mesh the root keeps retrying a router connection (`reason:201`,
NO_AP_FOUND, ~every 2.9 s) and the children are disassociated (`reason:4`,
"disassoc due to inactivity") a few tens of seconds after they attach.  Measured
on 2026-11-28: replies flow for the first ~30 s after a reboot and then stop
entirely, while `[route]` keeps printing - the root is sending to routing-table
entries that no longer exist.  A single long `bench.py` session therefore loses
every run after the first few, through no fault of the coded path.

This wrapper keeps each working window honest: it resets the two children (the
coordinator resets itself when `bench.py` opens its port), runs a few runs, then
starts over with fresh ids and a new `<out>-b<k>.jsonl` file.  The per-run JSONL
of every batch is concatenated into one file, so the evidence stays one run list.

    python3 tools/t03_run.py --name parity-3-2 --batches 5 --runs-per-batch 2 \
        -- --encoding parity --n 3 --k 2 --vec-len 4

Everything after `--` is handed to `coded/bench.py` unchanged.
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BENCH = os.path.join(ROOT, "coded", "bench.py")
RAW = os.path.join(ROOT, "raw")

# Reset order matters.  The root comes up first so its AP exists while the
# children scan; resetting the root *after* them leaves the children in
# `[SCAN] ... root:0 [weak]` / `[WND-RX] ... timeout` loops from which they never
# recover on their own.  Measured 2026-11-28, three boards, 192.168.4.x mesh.
ROOT_PORT = "/dev/cu.usbserial-COORD"
CHILDREN = ("/dev/cu.usbmodem-A", "/dev/cu.usbmodem-B")


def _reset(port):
    subprocess.run(["esptool", "--port", port, "-b", "115200", "chip-id"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=False)


def reset_mesh(settle):
    """Root, then children, then `settle` seconds for the children to associate."""
    _reset(ROOT_PORT)
    time.sleep(3.0)
    for port in CHILDREN:
        _reset(port)
    time.sleep(settle)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True, help="prefix for the raw files")
    ap.add_argument("--batches", type=int, default=5)
    ap.add_argument("--runs-per-batch", type=int, default=2)
    ap.add_argument("--boot", type=float, default=0.0,
                    help="seconds bench.py drains before its first run (the mesh "
                         "has already been settled by --settle)")
    ap.add_argument("--settle", type=float, default=22.0,
                    help="seconds to wait after the children are reset")
    ap.add_argument("--id-step", type=int, default=1000,
                    help="ids advance this much per batch, so a late reply "
                         "cannot be mistaken for a fresh one")
    ap.add_argument("bench_args", nargs=argparse.REMAINDER,
                    help="passed to coded/bench.py after `--`")
    args = ap.parse_args()

    bench_args = [a for a in args.bench_args if a != "--"]
    os.makedirs(RAW, exist_ok=True)
    merged = os.path.join(RAW, "T-03-%s.jsonl" % args.name)
    summaries = []
    open(merged, "w", encoding="utf-8").close()

    for b in range(args.batches):
        reset_mesh(args.settle)
        base = 1000 + b * args.id_step
        part = os.path.join(RAW, "T-03-%s-b%d.jsonl" % (args.name, b))
        summ = os.path.join(RAW, "T-03-%s-b%d-summary.json" % (args.name, b))
        cmd = [sys.executable, BENCH, "--runs", str(args.runs_per_batch),
               "--boot", str(args.boot), "--id-base", str(base),
               "--out", part, "--summary", summ] + bench_args
        print("=== batch %d  id-base %d  (mesh settled %.0fs)"
              % (b, base, args.settle), flush=True)
        rc = subprocess.call(cmd, cwd=ROOT)
        print("--- batch %d rc=%d" % (b, rc), flush=True)
        if os.path.exists(part + ".runs"):
            with open(part + ".runs", encoding="utf-8") as f, \
                    open(merged, "a", encoding="utf-8") as g:
                for line in f:
                    line = line.strip()
                    if line:
                        g.write(line + "\n")
        if os.path.exists(summ):
            with open(summ, encoding="utf-8") as f:
                summaries.append(json.load(f)["summary"])

    ok = 0
    total = 0
    with open(merged, encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            total += 1
            coded = row.get("coded") or {}
            direct = row.get("direct") or {}
            ok += 1 if coded.get("ok") else 0
    out = {"name": args.name, "batches": args.batches,
           "runs_per_batch": args.runs_per_batch, "runs": total,
           "coded_ok": ok, "per_batch": summaries,
           "jsonl": os.path.relpath(merged, ROOT)}
    path = os.path.join(RAW, "T-03-%s-summary.json" % args.name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    print(json.dumps({"name": args.name, "runs": total, "coded_ok": ok,
                      "summary": os.path.relpath(path, ROOT)}, sort_keys=True))


if __name__ == "__main__":
    main()
