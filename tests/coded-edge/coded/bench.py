#!/usr/bin/env python3
"""T-03 normal-path benchmark: coded vs direct vs local, on the real boards.

    python3 coded/bench.py --task mv --encoding parity --n 3 --k 2 --runs 10 \
        --vec-len 4 --seed 20261128 --out ../raw/T-03-parity-20261128.jsonl

One serial session for the whole benchmark (the coordinator is reset once when
the port opens, then we wait `--boot` seconds so the mesh stops re-syncing).
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import codec  # noqa: E402
import dispatch  # noqa: E402
import tasks  # noqa: E402


def stats(values):
    vals = [v for v in values if v is not None]
    if not vals:
        return {"n": 0}
    return {"n": len(vals), "median": round(statistics.median(vals), 3),
            "max": round(max(vals), 3), "min": round(min(vals), 3)}


def local_ms(task):
    t0 = time.perf_counter()
    want = codec.dot_rows([row for blk in task["blocks"] for row in blk], task["x"])
    ms = (time.perf_counter() - t0) * 1000.0
    assert want == task["want"]
    return ms


def drain(link, seconds=0.4):
    """Throw away anything still in flight before the next request.

    An early-stopped run leaves the (n-k) slow shards still on their way; they
    are answers to the previous ids, so reading them as this run's traffic
    would only add noise.
    """
    link.pump(time.monotonic() + seconds)


def reboot_boundary(run_index, every):
    """True when run `run_index` should start a fresh batch.

    The root keeps retrying a router connection that does not exist and its AP
    drops the children ("disassoc due to inactivity"); after 12 failed
    re-attachments a child stops trying, and from then on every reply is lost -
    the root still prints `[route]`, but it is sending to routing entries that
    are gone.  Measured 2026-11-28: replies flow for the first ~30 s after the
    children associate and stop afterwards.  `every` runs is therefore the
    longest honest session, and 0 means "never reset".
    """
    return bool(every) and run_index > 0 and run_index % every == 0


def reset_children(ports, report=print):
    """Pulse the reset line of each child board so it re-arms its mesh retries."""
    for port in ports:
        report("rebooting child on %s" % port)
        subprocess.run(["esptool", "--port", port, "-b", "115200", "chip-id"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=False)


def run_mv(args, link, rec, out):
    runs = []
    for i in range(args.runs + args.runs_all):
        task = tasks.make_mv(args.seed + i, args.vec_len, args.k, args.block_rows)
        row = {"i": i, "seed": task["seed"], "local_ms": round(local_ms(task), 4)}
        wait_all = i >= args.runs
        if reboot_boundary(i, args.reboot_every):
            reset_children(args.child_ports)
            drain(link, args.reboot_drain)
        drain(link)
        try:
            row["coded"] = dispatch.run_coded_mv(
                link, task, args.encoding, args.n, args.k, timeout=args.timeout,
                early_stop=args.n if wait_all else None,
                to_local=tuple(args.to_local), first_id=args.id_base + 10 * i, recorder=rec,
                run=i, gap=args.gap)
        except dispatch.CannotReconstruct as exc:
            row["coded"] = exc.result
        drain(link)
        try:
            row["direct"] = dispatch.run_direct_mv(
                link, task, timeout=args.timeout, first_id=args.id_base + 10 * i + 5,
                recorder=rec, run=i, gap=args.gap)
        except dispatch.CannotReconstruct as exc:
            row["direct"] = exc.result
        row["wait_all"] = wait_all
        runs.append(row)
        print("[%02d] seed=%d coded=%s t_k=%s copies=%s direct=%s t=%s local=%.3fms"
              % (i, task["seed"], row["coded"].get("ok"), row["coded"].get("t_k_s"),
                 row["coded"].get("physical_copies"), row["direct"].get("ok"),
                 row["direct"].get("t_k_s"), row["local_ms"]), flush=True)
        out.write(json.dumps(row, sort_keys=True) + "\n")
        out.flush()
    return runs


def run_crc(args, link, rec, out):
    runs = []
    for i in range(args.runs):
        task = tasks.make_crc(args.seed + i, args.crc_len)
        row = {"i": i, "seed": task["seed"]}
        if reboot_boundary(i, args.reboot_every):
            reset_children(args.child_ports)
            drain(link, args.reboot_drain)
        drain(link)
        try:
            row["coded"] = dispatch.run_crc_repetition(
                link, task, n=args.n, timeout=args.timeout,
                first_id=args.id_base + 10 * i, recorder=rec, run=i, gap=args.gap)
        except dispatch.CannotReconstruct as exc:
            row["coded"] = exc.result
        runs.append(row)
        print("[%02d] seed=%d repeat=%s t=%s copies=%s"
              % (i, task["seed"], row["coded"].get("ok"), row["coded"].get("t_k_s"),
                 row["coded"].get("physical_copies")), flush=True)
        out.write(json.dumps(row, sort_keys=True) + "\n")
        out.flush()
    return runs


def summarise(args, runs):
    coded = [r["coded"] for r in runs]
    k_runs = [r for r in runs if not r.get("wait_all")]
    all_runs = [r for r in runs if r.get("wait_all")]
    summary = {
        "task": args.task, "encoding": args.encoding, "n": args.n, "k": args.k,
        "runs": len(runs), "seed": args.seed, "vec_len": args.vec_len,
        "block_rows": args.block_rows,
        "coded_ok": sum(1 for c in coded if c.get("ok")),
        "coded_attempts": len(coded),
        "coded_t_k_s": stats([c.get("t_k_s") for c in k_runs]),
        "coded_t_all_s": stats([c.get("t_last_s") for c in all_runs]),
        "physical_copies": stats([c.get("physical_copies") for c in coded]),
        "arrived": stats([c.get("arrived") for c in coded]),
        "rejected": stats([c.get("rejected") for c in coded]),
        "decode_ms": stats([c.get("decode_ms") for c in coded]),
        "req_bytes": stats([max(c.get("req_bytes") or [0]) for c in coded]),
        "redundancy": round(args.n / float(args.k), 3),
        "line_cap_bytes": tasks.LINE_MAX,
        "max_cells_per_shard": tasks.MAX_CELLS,
        "max_block_rows_here": tasks.max_block_rows(args.vec_len),
        "line_bytes_here": tasks.line_bytes(args.block_rows, args.vec_len),
        "to_local": sorted(args.to_local),
    }
    if args.task == "mv":
        summary["direct_ok"] = sum(1 for r in runs if r["direct"].get("ok"))
        summary["direct_t_s"] = stats([r["direct"].get("t_k_s") for r in k_runs])
        summary["direct_bytes"] = stats([max(r["direct"].get("req_bytes") or [0])
                                         for r in runs])
        summary["local_ms"] = stats([r["local_ms"] for r in runs])
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", choices=("mv", "crc"), default="mv")
    ap.add_argument("--encoding", default="parity")
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--k", type=int, default=2)
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--runs-all", type=int, default=0,
                    help="extra runs that also wait for all n shards")
    ap.add_argument("--vec-len", type=int, default=4)
    ap.add_argument("--block-rows", type=int, default=0, help="0 = the safe maximum")
    ap.add_argument("--crc-len", type=int, default=16)
    ap.add_argument("--seed", type=int, default=20261128)
    ap.add_argument("--timeout", type=float, default=45.0)
    ap.add_argument("--gap", type=float, default=1.5,
                    help="seconds between shard requests; the root drops a "
                         "broadcast sent closer than ~1 s to the previous one, "
                         "so 1.5 is the default (measured 2026-11-28)")

    ap.add_argument("--boot", type=float, default=20.0)
    ap.add_argument("--to-local", type=int, nargs="*", default=[],
                    help="shard numbers the coordinator computes locally")
    ap.add_argument("--id-base", type=int, default=1000)
    ap.add_argument("--port", default=dispatch.HOST_PORT)
    ap.add_argument("--child-ports", nargs="*", default=[],
                    help="child boards to reset between batches (see --reboot-every)")
    ap.add_argument("--reboot-every", type=int, default=0,
                    help="reset --child-ports and drain before every Nth run; "
                         "0 = never (one long session)")
    ap.add_argument("--reboot-drain", type=float, default=25.0,
                    help="seconds to wait after resetting the children so they "
                         "re-associate before the next batch")
    ap.add_argument("--out", required=True, help="per-run JSONL")
    ap.add_argument("--summary", default=None)
    ap.add_argument("--verbose", action="store_true",
                    help="print every line sent and every line received")

    args = ap.parse_args()

    if args.block_rows == 0:
        # a `to":"coordinator"` suffix costs 20 B of the same 254 B line, so the
        # safe row count is smaller once any shard is routed locally
        args.block_rows = tasks.max_block_rows(args.vec_len, to_local=bool(args.to_local))
    if args.block_rows < 1:
        sys.exit("vec-len %d leaves no room for even one row" % args.vec_len)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    link = dispatch.Link(args.port)
    link.echo = args.verbose
    try:
        print("booting: draining %gs" % args.boot, flush=True)
        link.pump(time.monotonic() + args.boot)
        rec = dispatch.Recorder(args.out)
        out = open(args.out + ".runs", "w", encoding="utf-8")
        with rec, out:
            runs = (run_mv if args.task == "mv" else run_crc)(args, link, rec, out)
        summary = summarise(args, runs)
        print(json.dumps(summary, indent=1, sort_keys=True))
        if args.summary:
            with open(args.summary, "w", encoding="utf-8") as f:
                json.dump({"summary": summary, "runs": runs}, f, indent=1, sort_keys=True)
    finally:
        link.close()


if __name__ == "__main__":
    main()
