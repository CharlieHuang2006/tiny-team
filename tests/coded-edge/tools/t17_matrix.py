#!/usr/bin/env python3
"""T-17: the T-04 fault matrix F1-F9, run against the REAL ESP-NOW link.

Same scenario table, same `plan()/decide()/expect()/grade()` as coded/matrix.py
(imported, not copied), same seeds as T-04 -- the only thing that changes is the
transport: `dispatch.Link` on the coordinator's USB port instead of
`simlink.SimLink`.  So a cell that differs from T-04 differs because of the real
link, not because the judge changed.

    python3 tools/t17_matrix.py --policies strict,accept_k
    python3 tools/t17_matrix.py --only F6 --runs 10 --policies strict
    python3 tools/t17_matrix.py --p1            # physical drop, 5 trials per child

F9 is a host-side check plus one board probe (a truncated line must be refused,
not executed); it never sends an over-long line, exactly as T-04 amended.

Ports: constants only, the three whitelisted ones; /dev/cu.usbmodem-X is
refused even if passed.
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "coded"))

import codec          # noqa: E402
import dispatch       # noqa: E402
import matrix         # noqa: E402
import tasks          # noqa: E402

RAW = os.path.join(ROOT, "raw")
# Product prefix.  T-18 re-uses this tool for its own cells (`--prefix T-18a`),
# so one implementation serves several 工单 without renaming files by hand.
PREFIX = "T-17"
SEED0 = 20261128            # same seed family as T-04's matrix
SMALL_ROWS = matrix.SMALL_ROWS
DRAIN_S = 1.0


def overlong_rows():
    """Rows that push a shard line past the 254 B cap (same +2/+3 as T-04)."""
    return tasks.max_block_rows(4) + 2


def one_run(link, enc, scenario, run, seed, rows, timeout, policy, gap):
    n, k = matrix.N_K[enc]
    gen = codec.generator(enc, n, k)
    task = tasks.make_mv(seed, 4, k, rows)
    shards = codec.encode_rows(task["blocks"], gen)
    p = matrix.plan(scenario, n, k)
    # Unique per run: a delayed reply (F4's y=3000) or a straggler from the
    # previous run must never be paired with this run's request.  Measured
    # 2026-11-28: with fixed ids one late F4 reply landed in the next run and
    # looked like a false accept.
    ids = dict((s, 4000 + 100 * run + s) for s in range(n))
    t0 = time.monotonic()
    lines, sent_at = {}, {}
    for s in p["send"]:
        lines[s] = tasks.mv_request(ids[s], s, shards[s], task["x"],
                                    inject=p["inject"].get(s))
        sent_at[s] = link.send(lines[s])
        time.sleep(gap)
    col = dispatch.collect(link, ids, rows, t0, timeout, p["early"],
                           None, run, scenario, lines, sent_at)
    d = matrix.decide(gen, dict((s, dispatch.cells_from_hex(v, rows))
                                for s, v in col["got"].items()), k, rows, policy)
    check = tasks.check_mv(d["blocks"], task) if d["blocks"] else None
    t_k = col["times"][k - 1] - t0 if len(col["times"]) >= k else None
    fault_shard = next((s for s, inj in sorted(p["inject"].items()) if "f" in inj), None)
    row = {
        "profile": "esp-now-real", "encoding": enc, "n": n, "k": k,
        "scenario": scenario, "run": run, "seed": seed, "rows": rows,
        "line_bytes": max(len(v) for v in lines.values()),
        "sent": sorted(p["send"]),
        "injected": dict((str(s), v) for s, v in sorted(p["inject"].items())),
        "arrived": sorted(col["got"]), "arrived_n": len(col["got"]),
        "rejected": [{"shard": r["rep"].get("r"), "why": r["why"]} for r in col["rejected"]],
        "stale": len(col["stale"]),
        "outcome": d["outcome"], "why": d["why"],
        "crosschecks": d["crosschecks"], "blamed": d["blamed"],
        "decoded_ok": bool(check and check["ok"]),
        "false_accept": bool(check and d["blocks"] and not check["ok"]),
        "expect": matrix.expect(scenario, enc),
        "t_k_s": None if t_k is None else round(t_k, 4),
        "t_last_s": round(col["times"][-1] - t0, 4) if col["times"] else None,
        "verify_crc": True, "policy": policy, "fault_shard": fault_shard,
        "fault_replied": (None if fault_shard is None
                          else fault_shard in col["got"]
                          or any(r["rep"].get("r") == fault_shard for r in col["rejected"])),
        "fault_caught": (None if fault_shard is None else
                         any(r["rep"].get("r") == fault_shard for r in col["rejected"])
                         or d["blamed"] == fault_shard
                         or d["outcome"] == "refused_inconsistent"),
        "port": link.port, "port_mac": link.mac,
    }
    if scenario == "F4":
        row["straggler_injected_ms"] = matrix.STRAGGLER_MS
        row["saved_s"] = None       # a real link has no due-time model to subtract
    row["ok"] = matrix.grade(row)
    return row


def run_f9(link, enc, runs, seed0, timeout):
    """F9: a line over the 254 B cap is refused before it is sent; a truncated
    line reaching the board must be refused too, never executed (T-04 amended)."""
    n, k = matrix.N_K[enc]
    gen = codec.generator(enc, n, k)
    made = []
    for run in range(runs):
        rows = overlong_rows() + run % 2
        task = tasks.make_mv(seed0 + run, 4, k, rows)
        shards = codec.encode_rows(task["blocks"], gen)
        tid = 6000 + 100 * run
        line = tasks.mv_request(tid, 0, shards[0], task["x"])
        refused, cut_sent = None, False
        try:
            link.send(line)
        except ValueError as exc:
            refused = str(exc)
        cut = line[:tasks.LINE_MAX]
        rep = None
        n0 = len(link.lines)
        try:
            link.send(cut)
            cut_sent = True
            # The coordinator's E_TOO_LONG reply carries no task id (main.c:119),
            # so match the first *refused* line in the window, not an id.
            for _, r in link.pump(time.monotonic() + timeout):
                if matrix.error_code(r) or "v" in r:
                    rep = r
                    break
        except ValueError as exc:
            refused = refused or str(exc)
        fresh = link.lines[n0:]
        # The 240 B transport cap refuses the 254 B line loudly on the board
        # ("[ENOW] ... refused (fragmentation not implemented)"); that is also a
        # refusal, and it means nothing was executed.
        transport_refused = any("payload_max" in s and "refused" in s for s in fresh)
        # The console's own refusal is a {"kind":"result", ..., "error":{"code":
        # "E_TOO_LONG"}} line, which parse_reply() ignores (it only knows
        # {"k":"r"}); read it off the console text.
        too_long = next((s for s in fresh if "E_TOO_LONG" in s), None)
        limit = None
        if too_long:
            try:
                limit = json.loads(too_long[too_long.find("{"):]).get("limit")
            except ValueError:
                limit = None
        code = matrix.error_code(rep or {})
        if code is None and too_long:
            code = "E_TOO_LONG"
        answered = bool(rep and "v" in rep)
        row = {
            "profile": "esp-now-real", "encoding": enc, "n": n, "k": k,
            "scenario": "F9", "run": run, "seed": seed0 + run, "rows": rows,
            "line_bytes": len(line.encode()), "cap_bytes": tasks.LINE_MAX,
            "dispatcher": "refused" if refused else "sent",
            "dispatcher_note": refused, "truncated_sent": cut_sent,
            "truncated_bytes": len(cut.encode()),
            "transport_refused": transport_refused, "console_limit": limit,
            "coordinator": code, "coordinator_answered": answered,
            "outcome": "refused_over_long", "expect": "refuse",
            "policy": "n/a", "verify_crc": True,
            "ok": (bool(refused) and not answered
                   and (code in ("E_TOO_LONG", "E_BAD_ARG") or transport_refused)),
            "port": link.port, "port_mac": link.mac,
        }
        made.append(row)
        print("F9 %-11s run=%d %dB dispatcher=%s transport_refused=%s board=%s answered=%s ok=%s"
              % (enc, run, row["line_bytes"], row["dispatcher"], transport_refused, code,
                 answered, row["ok"]), flush=True)
    return made


def run_p1(link, child_port, enc, trials, seed0, timeout):
    """P1: reset one child ~50 ms after the shards go out, then measure recovery.

    The reset is a real RTS pulse on a whitelisted child port (esptool chip-id,
    the same call bench.py's reset_children uses).  "Recovery" is the first
    normal reply after that, measured with a team_ping every 3 s.
    """
    n, k = matrix.N_K[enc]
    gen = codec.generator(enc, n, k)
    made = []
    for run in range(trials):
        task = tasks.make_mv(seed0 + run, 4, k, SMALL_ROWS)
        shards = codec.encode_rows(task["blocks"], gen)
        ids = dict((s, 7000 + 100 * run + s) for s in range(n))
        t0 = time.monotonic()
        lines, sent_at = {}, {}
        for s in range(n):
            lines[s] = tasks.mv_request(ids[s], s, shards[s], task["x"])
            sent_at[s] = link.send(lines[s])
            time.sleep(0.2)
        time.sleep(0.05)
        tr = time.monotonic()
        subprocess.run(["esptool", "--port", child_port, "-b", "115200", "chip-id"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        tr_done = time.monotonic()
        col = dispatch.collect(link, ids, SMALL_ROWS, t0, timeout, k, None, run, "P1",
                               lines, sent_at)
        d = matrix.decide(gen, dict((s, dispatch.cells_from_hex(v, SMALL_ROWS))
                                    for s, v in col["got"].items()), k, SMALL_ROWS, "strict")
        check = tasks.check_mv(d["blocks"], task) if d["blocks"] else None
        t_k = col["times"][k - 1] - t0 if len(col["times"]) >= k else None
        rec_s = None
        n0 = len(link.lines)
        t_rec_start = time.monotonic()
        while time.monotonic() - t_rec_start < 60.0:
            line = '{"task_type":"team_ping","from":"atlas","to":"coordinator"}'
            link.send(line)
            link.pump(time.monotonic() + 3.0)
            # parse_reply() only understands cc replies ({"k":"r"...}), so look
            # at the console text for the team_ping result line instead.
            if any('"task_type":"team_ping"' in s and '"kind":"result"' in s
                   for s in link.lines[n0:]):
                rec_s = round(time.monotonic() - tr, 2)
                break
        made.append({
            "profile": "esp-now-real", "encoding": enc, "scenario": "P1", "run": run,
            "child": child_port, "trials": trials,
            "reset_at_s": round(tr - t0, 3), "reset_cmd_s": round(tr_done - tr, 2),
            "arrived": sorted(col["got"]), "arrived_n": len(col["got"]),
            "outcome": d["outcome"], "decoded_ok": bool(check and check["ok"]),
            "false_accept": bool(check and d["blocks"] and not check["ok"]),
            "t_k_s": None if t_k is None else round(t_k, 4),
            "recovered_after_s": rec_s,
        })
        print("P1 %-11s child=%s run=%d arrived=%d outcome=%s recovered=%ss"
              % (enc, child_port.split("usbmodem")[-1], run, len(col["got"]),
                 d["outcome"], rec_s), flush=True)
    return made


def summarise(rows, policy):
    def cnt(pred):
        return sum(1 for r in rows if pred(r))
    tks = [r["t_k_s"] for r in rows if r.get("t_k_s") is not None]
    return {
        "policy": policy, "runs": len(rows),
        "decoded_ok": cnt(lambda r: r["decoded_ok"]),
        "false_accept": cnt(lambda r: r["false_accept"]),
        "refused_unverified": cnt(lambda r: r["outcome"] == "refused_unverified"),
        "refused_inconsistent": cnt(lambda r: r["outcome"] == "refused_inconsistent"),
        "refused_short": cnt(lambda r: r["outcome"] == "refused_short"),
        "located": cnt(lambda r: r["blamed"] is not None),
        "arrived_mean": round(statistics.mean([r["arrived_n"] for r in rows]), 2),
        "t_k_median_s": round(statistics.median(tks), 3) if tks else None,
        "rows_ok": cnt(lambda r: r["ok"]),
    }


def drain(link, secs=DRAIN_S):
    """Throw away console lines that belong to nothing (keep the next run clean)."""
    link.pump(time.monotonic() + secs)


def cell_file(scenario, enc, policy):
    suffix = "-strict" if policy == "strict" else ""
    return os.path.join(RAW, "%s-%s-%s%s.jsonl" % (PREFIX, scenario, enc, suffix))


def main():
    global PREFIX
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=dispatch.HOST_PORT)
    ap.add_argument("--policies", default="strict,accept_k")
    ap.add_argument("--encodings", default="parity,vandermonde")
    ap.add_argument("--only", default=None, help="comma list of scenarios, e.g. F6,F9")
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--timeout", type=float, default=12.0)
    ap.add_argument("--gap", type=float, default=0.2)
    ap.add_argument("--prefix", default=PREFIX, help="product prefix, e.g. T-18a")
    ap.add_argument("--p1", action="store_true", help="only the physical-drop trials")
    ap.add_argument("--p1-enc", default="parity")
    ap.add_argument("--p1-trials", type=int, default=5)
    ap.add_argument("--child-a", default="/dev/cu.usbmodem-A")
    ap.add_argument("--child-b", default="/dev/cu.usbmodem-B")
    args = ap.parse_args()
    PREFIX = args.prefix
    for p in (args.port, args.child_a, args.child_b):
        if p in dispatch.FORBIDDEN or p not in dispatch.ALLOWED:
            sys.exit("refusing port %s" % p)

    os.makedirs(RAW, exist_ok=True)
    summary = {"profile": "esp-now-real", "seeds": SEED0, "cells": [], "f9": [], "p1": [],
               "policies": args.policies, "encodings": args.encodings, "runs": args.runs}
    link = dispatch.Link(args.port)
    print("# T-17 real-board matrix on %s (mac %s)" % (link.port, link.mac), flush=True)
    try:
        if args.p1:
            for child in (args.child_a, args.child_b):
                rows = run_p1(link, child, args.p1_enc, args.p1_trials, SEED0, args.timeout)
                tag = child.split("usbmodem")[-1]
                with open(os.path.join(RAW, "%s-P1-%s.jsonl" % (PREFIX, tag)), "w", encoding="utf-8") as f:
                    for r in rows:
                        f.write(json.dumps(r, sort_keys=True) + "\n")
                rec = [r["recovered_after_s"] for r in rows if r["recovered_after_s"] is not None]
                summary["p1"].append({
                    "child": child, "runs": len(rows),
                    "decoded_ok": sum(1 for r in rows if r["decoded_ok"]),
                    "false_accept": sum(1 for r in rows if r["false_accept"]),
                    "outcomes": [r["outcome"] for r in rows],
                    "arrived": [r["arrived_n"] for r in rows],
                    "recovered_median_s": round(statistics.median(rec), 2) if rec else None,
                    "recovered_n": len(rec),
                })
        else:
            scenarios = (["F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9a", "F9"]
                         if not args.only else [s.strip() for s in args.only.split(",") if s.strip()])
            policies = [p.strip() for p in args.policies.split(",") if p.strip()]
            for scenario in scenarios:
                for enc in [e.strip() for e in args.encodings.split(",") if e.strip()]:
                    if scenario == "F9":
                        rows = run_f9(link, enc, args.runs, SEED0 + 900, args.timeout)
                        path = os.path.join(RAW, "%s-F9-%s.jsonl" % (PREFIX, enc))
                        with open(path, "w", encoding="utf-8") as f:
                            for r in rows:
                                f.write(json.dumps(r, sort_keys=True) + "\n")
                        summary["f9"].append({
                            "encoding": enc, "runs": len(rows),
                            "ok": sum(1 for r in rows if r["ok"]),
                            "line_bytes": sorted({r["line_bytes"] for r in rows}),
                            "board_codes": sorted({str(r["coordinator"]) for r in rows}),
                            "answered": sum(1 for r in rows if r["coordinator_answered"]),
                            "file": os.path.relpath(path, ROOT),
                        })
                        continue
                    rows_n = SMALL_ROWS if scenario != "F9a" else tasks.max_block_rows(4)
                    for policy in policies:
                        rows = []
                        for run in range(args.runs):
                            drain(link)
                            rows.append(one_run(link, enc, scenario, run, SEED0 + run,
                                                rows_n, args.timeout, policy, args.gap))
                        path = cell_file(scenario, enc, policy)
                        with open(path, "w", encoding="utf-8") as f:
                            for r in rows:
                                f.write(json.dumps(r, sort_keys=True) + "\n")
                        s = summarise(rows, policy)
                        s.update({"scenario": scenario, "encoding": enc, "rows": rows_n,
                                  "file": os.path.relpath(path, ROOT)})
                        summary["cells"].append(s)
                        print("%-4s %-11s %-9s ok=%2d/%d false_accept=%d decoded=%2d "
                              "refused=%d/%d/%d located=%d t_k=%s"
                              % (scenario, enc, policy, s["rows_ok"], s["runs"],
                                 s["false_accept"], s["decoded_ok"],
                                 s["refused_short"], s["refused_unverified"],
                                 s["refused_inconsistent"], s["located"],
                                 s["t_k_median_s"]), flush=True)
                        if policy == "strict" and s["false_accept"]:
                            print("STOP: strict policy produced a false accept in %s/%s"
                                  % (scenario, enc), flush=True)
                            with open(os.path.join(RAW, "%s-summary.json" % PREFIX), "w",
                                      encoding="utf-8") as f:
                                json.dump(summary, f, indent=1, sort_keys=True)
                            raise SystemExit(2)
        path_sum = os.path.join(RAW, "%s-summary.json" % PREFIX)
        if os.path.exists(path_sum):
            # Merge, do not clobber: a `--only F9` re-run must not erase the cells.
            try:
                with open(path_sum, encoding="utf-8") as f:
                    old = json.load(f)
            except ValueError:
                old = {}
            if old.get("cells") and not args.only:
                pass                      # a full run replaces every cell anyway
            merged = {}
            for c in (old.get("cells") or []) + summary["cells"]:
                merged[(c["scenario"], c["encoding"], c["policy"])] = c
            summary["cells"] = [merged[k] for k in sorted(merged)]
            merged_f9 = {}
            for c in (old.get("f9") or []) + summary["f9"]:
                merged_f9[c["encoding"]] = c
            summary["f9"] = [merged_f9[k] for k in sorted(merged_f9)]
            merged_p1 = {}
            for c in (old.get("p1") or []) + summary["p1"]:
                merged_p1[c["child"]] = c
            summary["p1"] = [merged_p1[k] for k in sorted(merged_p1)]
        with open(path_sum, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=1, sort_keys=True)
        print("# summary -> raw/%s-summary.json  (policies=%s, runs/cell=%d)"
              % (PREFIX, args.policies, args.runs), flush=True)
    finally:
        try:
            link.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

