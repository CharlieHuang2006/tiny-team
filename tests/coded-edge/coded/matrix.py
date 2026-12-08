"""T-04 fault matrix F1-F9 over `SimLink`, two link profiles, two encodings.

Everything the matrix says is written under `../raw/` as one `.jsonl` per
(scenario, encoding, profile) plus a summary; the report quotes those files.
No number here is authored - they are all copies of `tasks`/`codec` outputs and
of the model's own clock, and the model's two link parameters come from
`raw/T-10-after-patient.json` (see `simlink.MEASURED`).

    python3 coded/matrix.py                     # full matrix, 10 runs per cell
    python3 coded/matrix.py --only F6 --runs 20
    python3 coded/matrix.py --mutation           # M1: CRC check off

Scenario definitions follow 03-工单/T-04.md.  `d=1` is the drop, `y=<ms>` the
straggler, `f=1` the stale-checksum lie, `f=2` the self-consistent lie.
"""
import argparse
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import codec
import dispatch
import simlink
import tasks

ENCODINGS = ("parity", "vandermonde")  # (3,2) and (4,2) MDS
N_K = {"parity": (3, 2), "vandermonde": (4, 2)}
SCENARIOS = ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9a", "F9")
RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "raw")
SMALL_ROWS = 4          # F1-F8: 68 B shard lines, same shape as T-03 runs
LONG_ROWS = None        # F9a: filled from tasks.max_block_rows(4) -> 240 B
STRAGGLER_MS = 3000     # F4: "delay_ms far beyond the others"


def plan(scenario, n, k):
    """Which shards go out, which fault each carries, and when we stop waiting."""
    base = {"send": list(range(n)), "inject": {}, "early": n}
    if scenario == "F1":
        return base
    if scenario == "F2":                        # n-k boards never answer
        return {"send": list(range(k)), "inject": {}, "early": k}
    if scenario == "F3":                        # one board silent
        p = dict(base)
        p["inject"] = {n - 1: {"d": 1}}
        p["early"] = n - 1
        return p
    if scenario == "F4":                        # one board very late
        p = dict(base)
        p["inject"] = {n - 1: {"y": STRAGGLER_MS}}
        p["early"] = n - 1
        return p
    if scenario == "F5":                        # value wrong, checksum on old value
        return {"send": list(range(n)), "inject": {1: {"f": 1}}, "early": n}
    if scenario == "F6":                        # value and checksum both wrong
        return {"send": list(range(n)), "inject": {1: {"f": 2}}, "early": n}
    if scenario == "F7":                        # two boards silent at once
        p = dict(base)
        p["inject"] = {0: {"d": 1}, 1: {"d": 1}}
        p["early"] = max(1, n - 2)
        return p
    if scenario == "F8":                        # fewer than k ever sent
        return {"send": list(range(k - 1)), "inject": {}, "early": k - 1}
    if scenario == "F9a":                       # 128 < line <= 254 B
        return base
    raise ValueError("F9 is built by run_overlong, not by plan")


def decide(gen, results, k, w, policy="strict"):
    """Turn the shards that arrived into an answer, or into an explicit refusal.

    One path only: consistency check first (k+1 or more shards), then single-shard
    localisation (k+2 or more), never a silent guess.

    `policy` is the only policy switch, and it is about the exactly-k case, where
    MDS gives no redundancy left: "strict" (the default, Gary's T-04 ruling, T-12
    B) refuses, because a checksum-consistent lie (F6) is invisible when nothing
    is left over; "accept_k" decodes instead (the T-04 table's other column).
    """
    avail = sorted(results)
    if len(avail) < k:
        return {"outcome": "refused_short", "blocks": None, "blamed": None,
                "crosschecks": 0, "why": "%d shard(s) < k=%d" % (len(avail), k)}
    if len(avail) == k:
        if policy == "strict":
            return {"outcome": "refused_unverified", "blocks": None, "blamed": None,
                    "crosschecks": 0,
                    "why": "exactly k: no shard left over to cross-check"}
        blocks = codec.decode_results(gen, [(s, results[s]) for s in avail], k, w)
        return {"outcome": "decoded", "blocks": blocks, "blamed": None,
                "crosschecks": 1, "why": "exactly k: nothing to cross-check"}
    try:
        blocks, checks = codec.decode_consistent(gen, results, k, w)
        return {"outcome": "decoded", "blocks": blocks, "blamed": None,
                "crosschecks": checks, "why": "%d subsets agree" % checks}
    except codec.InconsistentShards as exc:
        disagree = str(exc)
        try:
            blocks, blamed = codec.decode_locate(gen, results, k, w)
        except (codec.NotEnoughShards, codec.InconsistentShards) as exc2:
            return {"outcome": "refused_inconsistent", "blocks": None, "blamed": None,
                    "crosschecks": 0, "why": "%s / %s" % (disagree, exc2)}
        return {"outcome": "decoded", "blocks": blocks, "blamed": blamed,
                "crosschecks": 0,
                "why": "shard %d named wrong, decoded from the rest" % blamed}


def expect(scenario, enc):
    if scenario in ("F1", "F2", "F3", "F4", "F5", "F9a"):
        return "decoded"
    if scenario == "F6":
        return "locate" if enc == "vandermonde" else "refuse"
    if scenario == "F7":
        return "decoded" if enc == "vandermonde" else "refuse_short"
    if scenario == "F8":
        return "refuse_short"
    raise ValueError(scenario)


def grade(row):
    """ok = the row did what 工单 asked for, and never invented an answer."""
    if row["false_accept"]:
        return False
    want = row["expect"]
    if want == "decoded":
        return row["decoded_ok"]
    if want == "locate":
        return row["decoded_ok"] and row["blamed"] == 1
    if want == "refuse":
        return row["outcome"] == "refused_inconsistent" and row["blamed"] is None
    if want == "refuse_short":
        return row["outcome"] == "refused_short"
    raise ValueError(want)


def run_mv(profile, enc, scenario, run, seed, clock, rows, timeout=6.0,
           verify_crc=True, policy="strict"):
    n, k = N_K[enc]
    gen = codec.generator(enc, n, k)
    task = tasks.make_mv(seed, 4, k, rows)
    shards = codec.encode_rows(task["blocks"], gen)
    p = plan(scenario, n, k)
    ids = dict((s, 4000 + s) for s in range(n))
    link = simlink.SimLink(profile, seed=seed * 7 + 1, clock=clock)
    with simlink.virtual_time(clock):
        t0 = clock.monotonic()
        lines, sent_at = {}, {}
        for s in p["send"]:
            lines[s] = tasks.mv_request(ids[s], s, shards[s], task["x"],
                                        inject=p["inject"].get(s))
            sent_at[s] = link.send(lines[s])
        col = dispatch.collect(link, ids, rows, t0, timeout, p["early"],
                               None, run, scenario, lines, sent_at,
                               verify_crc=verify_crc)
        d = decide(gen, dict((s, dispatch.cells_from_hex(v, rows))
                             for s, v in col["got"].items()), k, rows, policy)
        end = clock.monotonic()
    fault_shard = next((s for s, inj in sorted(p["inject"].items()) if "f" in inj),
                       None)
    check = tasks.check_mv(d["blocks"], task) if d["blocks"] else None
    t_k = col["times"][k - 1] - t0 if len(col["times"]) >= k else None
    row = {
        "profile": profile["name"], "encoding": enc, "n": n, "k": k,
        "scenario": scenario, "run": run, "seed": seed, "rows": rows,
        "line_bytes": max(len(v) for v in lines.values()),
        "sent": sorted(p["send"]),
        "injected": dict((str(s), v) for s, v in sorted(p["inject"].items())),
        "arrived": sorted(col["got"]), "arrived_n": len(col["got"]),
        "rejected": [{"shard": r["rep"].get("r"), "why": r["why"]}
                     for r in col["rejected"]],
        "stale": len(col["stale"]),
        "outcome": d["outcome"], "why": d["why"],
        "crosschecks": d["crosschecks"], "blamed": d["blamed"],
        "decoded_ok": bool(check and check["ok"]),
        "false_accept": bool(check and d["blocks"] and not check["ok"]),
        "expect": expect(scenario, enc),
        "t_k_s": None if t_k is None else round(t_k, 4),
        "t_last_s": round(col["times"][-1] - t0, 4) if col["times"] else None,
        "t_total_s": round(end - t0, 4),
        "verify_crc": verify_crc, "policy": policy,
        "fault_shard": fault_shard,
        # replied: the faulty reply did reach us (accepted or thrown away)
        "fault_replied": (None if fault_shard is None
                          else fault_shard in col["got"]
                          or any(r["rep"].get("r") == fault_shard
                                 for r in col["rejected"])),
        "fault_caught": (None if fault_shard is None else
                         any(r["rep"].get("r") == fault_shard
                             for r in col["rejected"])
                         or d["blamed"] == fault_shard
                         or d["outcome"] == "refused_inconsistent"),
    }
    if scenario == "F4":
        sched = link.schedule[n - 1]
        due = None if sched["due_s"] is None else sched["due_s"] - t0
        row["straggler_due_s"] = None if due is None else round(due, 4)
        row["saved_s"] = (None if (due is None or t_k is None)
                          else round(due - t_k, 4))
    if scenario in ("F3", "F5", "F6", "F7", "F9a"):
        row["schedule"] = dict((str(s), v) for s, v in sorted(link.schedule.items()))
    row["ok"] = grade(row)
    return row


def error_code(rep):
    """The code a refusal carries: shell refusals say `error.code`, the task
    layer says `e.c` (coded_op), and a plain reply carries neither."""
    if not isinstance(rep, dict):
        return None
    return rep.get("error", {}).get("code") or rep.get("e", {}).get("c")


def run_overlong(profile, enc, run, seed, clock):
    """F9: a shard line over the 254 B cap - refused, never truncated into work."""
    n, k = N_K[enc]
    gen = codec.generator(enc, n, k)
    rows = LONG_ROWS + 2 + run % 2                      # 268 B / 284 B
    task = tasks.make_mv(seed, 4, k, rows)
    shards = codec.encode_rows(task["blocks"], gen)
    line = tasks.mv_request(6000 + run, 0, shards[0], task["x"])
    link = simlink.SimLink(profile, seed=seed, clock=clock)
    try:
        link.send(line)
        refused_by = None
    except ValueError as exc:
        refused_by = str(exc)
    rep = simlink.board_reply(line)                     # if it reached the board
    cut = simlink.board_reply(line[:simlink.LINE_MAX])  # if it were truncated
    return {
        "profile": profile["name"], "encoding": enc, "n": n, "k": k,
        "scenario": "F9", "run": run, "seed": seed, "rows": rows,
        "line_bytes": len(line.encode()), "cap_bytes": simlink.LINE_MAX,
        "dispatcher": "refused" if refused_by else "sent",
        "dispatcher_note": refused_by,
        "lines_on_wire": len(link.sent),
        "coordinator": error_code(rep),
        "coordinator_answered": "v" in rep,
        "truncated_line_code": error_code(cut),
        "truncated_line_answered": "v" in cut,
        "outcome": "refused_over_long",
        "expect": "refuse",
        "policy": "n/a",
        "verify_crc": True,
        "ok": bool(refused_by)
              and error_code(rep) == "E_TOO_LONG"
              and error_code(cut) is not None
              and "v" not in rep and "v" not in cut and not link.sent,
    }


def run_mutation(profile, enc, run, seed, clock, verify_crc):
    """M1: exactly k shards arrive, one of them a lie - the CRC is the only guard.

    With the check on, the lie is rejected and the run must refuse.  With the
    check off it is read as an answer: that false accept is the point of the
    mutation, and the shipped dispatcher must never reach it.

    M1 is deliberately run under `accept_k`: it asks whether the CRC guard holds
    when a run decodes from exactly k, which is the only setting where that guard
    is load-bearing.  Under `strict` the exactly-k case is refused before the CRC
    can matter, so the mutation would prove nothing (T-12 §4).
    """
    policy = "accept_k"
    n, k = N_K[enc]
    gen = codec.generator(enc, n, k)
    task = tasks.make_mv(seed, 4, k, SMALL_ROWS)
    shards = codec.encode_rows(task["blocks"], gen)
    ids = dict((s, 4000 + s) for s in range(n))
    link = simlink.SimLink(profile, seed=seed * 7 + 1, clock=clock)
    with simlink.virtual_time(clock):
        t0 = clock.monotonic()
        lines, sent_at = {}, {}
        for s in range(k):
            inj = {"f": 1} if s == k - 1 else None
            lines[s] = tasks.mv_request(ids[s], s, shards[s], task["x"], inject=inj)
            sent_at[s] = link.send(lines[s])
        col = dispatch.collect(link, ids, SMALL_ROWS, t0, 6.0, k, None, run, "M1",
                               lines, sent_at, verify_crc=verify_crc)
        d = decide(gen, dict((s, dispatch.cells_from_hex(v, SMALL_ROWS))
                             for s, v in col["got"].items()), k, SMALL_ROWS,
                   policy=policy)
    check = tasks.check_mv(d["blocks"], task) if d["blocks"] else None
    row = {
        "profile": profile["name"], "encoding": enc, "n": n, "k": k,
        "scenario": "M1", "run": run, "seed": seed,
        "line_bytes": max(len(v) for v in lines.values()),
        "sent": sorted(lines), "injected": {str(k - 1): {"f": 1}},
        "arrived": sorted(col["got"]), "arrived_n": len(col["got"]),
        "rejected": [{"shard": r["rep"].get("r"), "why": r["why"]}
                     for r in col["rejected"]],
        "outcome": d["outcome"], "why": d["why"],
        "decoded_ok": bool(check and check["ok"]),
        "false_accept": bool(check and d["blocks"] and not check["ok"]),
        "verify_crc": verify_crc, "policy": policy,
        "fault_shard": k - 1,
        "fault_replied": ((k - 1) in col["got"]
                          or any(r["rep"].get("r") == k - 1
                                 for r in col["rejected"])),
        "fault_caught": any(r["rep"].get("r") == k - 1 for r in col["rejected"]),
        "t_total_s": None,
    }
    return row


def summarise(rows):
    cells, order = {}, []
    for row in rows:
        key = (row["scenario"], row["encoding"], row["profile"],
               row.get("verify_crc", True), row.get("policy", "strict"))
        if key not in cells:
            cells[key] = []
            order.append(key)
        cells[key].append(row)
    out = []
    for key in order:
        group = cells[key]
        t_k = [r["t_k_s"] for r in group if r.get("t_k_s") is not None]
        t_total = [r["t_total_s"] for r in group if r.get("t_total_s") is not None]
        saved = [r["saved_s"] for r in group if r.get("saved_s") is not None]
        cell = {
            "scenario": key[0], "encoding": key[1], "profile": key[2],
            "verify_crc": key[3], "policy": key[4], "runs": len(group),
            "expect": group[0].get("expect"),
            "restored_bit_exact": sum(1 for r in group if r.get("decoded_ok")),
            "false_accept": sum(1 for r in group if r.get("false_accept")),
            "refused_short": sum(1 for r in group
                                 if r.get("outcome") == "refused_short"),
            "refused_unverified": sum(1 for r in group
                                      if r.get("outcome") == "refused_unverified"),
            "refused_inconsistent": sum(1 for r in group
                                        if r.get("outcome") == "refused_inconsistent"),
            "refused_over_long": sum(1 for r in group
                                     if r.get("outcome") == "refused_over_long"),
            "located": sum(1 for r in group if r.get("blamed") is not None),
            "crc_rejected_runs": sum(1 for r in group
                                     if any("crc16" in x["why"]
                                            for x in r.get("rejected", []))),
            "ok_runs": sum(1 for r in group if r.get("ok")),
            "fault_replied_runs": sum(1 for r in group if r.get("fault_replied")),
            "fault_caught_runs": sum(1 for r in group if r.get("fault_caught")),
            "line_bytes_max": max(r.get("line_bytes", 0) for r in group),
            "t_k_median_s": round(statistics.median(t_k), 4) if t_k else None,
            "t_total_median_s": round(statistics.median(t_total), 4) if t_total else None,
        }
        if saved:
            cell["saved_median_s"] = round(statistics.median(saved), 4)
        if cell["fault_replied_runs"]:
            cell["fault_caught_rate"] = round(
                cell["fault_caught_runs"] / float(cell["fault_replied_runs"]), 3)
        if key[0] == "M1":
            cell["mutation"] = "CRC16 check off" if not key[3] else "shipped dispatcher"
        out.append(cell)
    return out


def print_table(summary):
    head = ("| 场景 | 编码 | 链路 | 策略 | CRC检查 | 次数 | 逐位还原 | 误采信 | "
            "发现错数 | 明确拒收 | 定位到错份 | 行字节 | t_k 中位 s |")
    print(head)
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for c in summary:
        refused = (c["refused_short"] + c["refused_inconsistent"]
                   + c["refused_over_long"] + c["refused_unverified"])
        detected = c["crc_rejected_runs"] + c["located"] + c["refused_inconsistent"]
        print("| %s | %s | %s | %s | %s | %d | %d | %d | %d | %d | %d | %d | %s |"
              % (c["scenario"], c["encoding"], c["profile"], c["policy"],
                 "on" if c["verify_crc"] else "OFF", c["runs"],
                 c["restored_bit_exact"], c["false_accept"], detected, refused,
                 c["located"], c["line_bytes_max"],
                 "-" if c["t_k_median_s"] is None else "%.3f" % c["t_k_median_s"]))


def rows_for(scenario):
    if scenario == "F9a":
        return LONG_ROWS
    if scenario == "F9":
        return LONG_ROWS + 2
    return SMALL_ROWS


def write_jsonl(path, rows):
    with open(path, "w") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def main(argv=None):
    global LONG_ROWS
    ap = argparse.ArgumentParser(description="T-04 fault matrix over SimLink")
    ap.add_argument("--runs", type=int, default=10, help="runs per cell (工单: >= 10)")
    ap.add_argument("--seed", type=int, default=20261128)
    ap.add_argument("--only", default="", help="comma separated scenarios, e.g. F6,F9")
    ap.add_argument("--encodings", default=",".join(ENCODINGS))
    ap.add_argument("--profiles", default="ideal,measured")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--mutation", action="store_true", help="also run M1 (CRC off)")
    ap.add_argument("--policy", default="strict", choices=("strict", "accept_k"),
                    help="strict (default, Gary's T-04 ruling): refuse when exactly k "
                         "shards arrived, no cross-check left; accept_k: decode anyway "
                         "(the T-04 table's other column)")
    ap.add_argument("--suffix", default="",
                    help="appended to every file name; use -v2 to add a run without "
                         "overwriting the T-04 originals")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    LONG_ROWS = tasks.max_block_rows(4)
    out_dir = args.out_dir or os.path.normpath(RESULTS)
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)
    wanted = [s.strip() for s in args.only.split(",") if s.strip()]
    scenarios = [s for s in SCENARIOS if not wanted or s in wanted]
    profiles = [simlink.PROFILES[p.strip()] for p in args.profiles.split(",") if p.strip()]
    encodings = [e for e in ENCODINGS if e in [x.strip() for x in args.encodings.split(",")]]
    if not scenarios:
        ap.error("no scenario matched --only=%r" % args.only)

    rows, written = [], []
    for profile in profiles:
        for enc in encodings:
            for scenario in scenarios:
                clock = simlink.Clock()
                cell = []
                for run in range(args.runs):
                    seed = args.seed + run
                    if scenario == "F9":
                        cell.append(run_overlong(profile, enc, run, seed, clock))
                    else:
                        cell.append(run_mv(profile, enc, scenario, run, seed, clock,
                                           rows_for(scenario), policy=args.policy))
                name = "T-04-%s-%s-%s%s%s.jsonl" % (
                    scenario, enc, profile["name"],
                    "-strict" if args.policy == "strict" else "", args.suffix)
                path = os.path.join(out_dir, name)
                write_jsonl(path, cell)
                written.append(name)
                rows.extend(cell)
    if args.mutation:
        for profile in profiles:
            for enc in encodings:
                for verify_crc, tag in ((True, "crc-on"), (False, "crc-off")):
                    clock = simlink.Clock()
                    cell = [run_mutation(profile, enc, run, args.seed + run, clock,
                                         verify_crc)
                            for run in range(args.runs)]
                    name = "T-04-M1-%s-%s-%s%s%s.jsonl" % (
                        enc, profile["name"], tag,
                        "-strict" if args.policy == "strict" else "", args.suffix)
                    path = os.path.join(out_dir, name)
                    write_jsonl(path, cell)
                    written.append(name)
                    rows.extend(cell)

    summary = summarise(rows)
    kind = "mutation" if args.mutation else "summary"
    if args.policy == "strict":
        kind += "-strict"
    sum_path = os.path.join(out_dir, "T-04-%s%s.json" % (kind, args.suffix))
    with open(sum_path, "w") as fh:
        json.dump({"runs_per_cell": args.runs, "seed": args.seed,
                   "policy": args.policy,
                   "long_rows": LONG_ROWS, "files": written, "cells": summary},
                  fh, indent=1, sort_keys=True)
        fh.write("\n")
    if not args.quiet:
        print_table(summary)
        print("")
        print("%d rows in %d files -> %s" % (len(rows), len(written), out_dir))
        print("summary: %s" % sum_path)
    bad = [c for c in summary if c["false_accept"] and c["verify_crc"]]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())



