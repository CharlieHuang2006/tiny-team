#!/usr/bin/env python3
"""T-10 step 4a: id-paired request->reply latency (no `nearest ping` guessing).

Sends `cc` requests whose task id is unique, then matches each reply by that id
and records send time, reply time and the difference.  T-08's `team_ping` had
no id, so "which ping does this reply answer" was ambiguous and produced the
19 ms pairing artefact T-09 exposed; this tool removes the ambiguity.

Two modes, both in one run:

  --runs N --interval S    one request, wait for its reply (or timeout), sleep S
  --burst K --burst-gap G  K requests back to back, each with its own id, all
                           awaited in one pass: the per-rank latency shows
                           whether the queue behind a busy drain grows with rank

    python3 tools/t10_probe.py --tag before --runs 10 --interval 10 \
        --burst 3 --burst-gap 0.3 \
        --log raw/T-10-before-probe.log --json raw/T-10-before-probe.json

Stdlib only.  Ports are constants; /dev/cu.usbmodem-X is refused.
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

import dispatch   # noqa: E402  (Link, crc16_ccitt, ALLOWED)
import tasks      # noqa: E402

ALLOWED = dispatch.ALLOWED
HOST_PORT = dispatch.HOST_PORT


def hex4(values):
    return "".join("%04x" % v for v in values)


def one_request(task_id, seed, vec_len=4, rows=10):
    task = tasks.make_mv(seed, vec_len, 1, rows)
    req = tasks.mv_request(task_id, 0, task["blocks"][0], task["x"])
    return req, hex4(task["want"]), len(req.encode())


def await_ids(link, ids, timeout, t0, log, poke=0.0, raw=False):
    """Drain the console until every id in `ids` answered or `timeout` passed.

    `poke` > 0 sends a bare newline every `poke` seconds while waiting.  Before
    the T-10 fix the root only read one mesh message per console loop, so a
    reply could sit in the queue forever unless input kept arriving; the poked
    run is the control that separates "child did not answer" from "root did not
    drain".  A bare newline executes nothing on the root.

    `raw` also records every console line (Link.lines), not just replies, so the
    evidence for a claim like "the reply was printed with no console input
    after it" lives in the log rather than in the analyst's memory.
    """
    got = {}
    stale = 0
    deadline = t0 + timeout
    last_poke = 0.0
    seen = len(link.lines)
    while len(got) < len(ids) and time.monotonic() < deadline:
        now = time.monotonic()
        for t, rep in link.pump(min(deadline, now + 0.5)):
            tid = rep.get("i")
            if tid not in ids or rep.get("r") != 0 or tid in got:
                stale += (tid not in ids)
                continue
            got[tid] = (round(t - t0, 4), rep)
            log("<   id=%s r=0 v=%s c=%s t=%.3f"
                % (tid, rep.get("v"), rep.get("c"), t - t0))
        if raw:
            tnow = time.monotonic() - t0
            for ln in link.lines[seen:]:
                log("[r] t<=%.3f %s" % (tnow, ln))
            seen = len(link.lines)
        if poke > 0 and time.monotonic() - last_poke >= poke:
            link.send("\n")
            last_poke = time.monotonic()
    return got, stale


def check(rep, want):
    v = rep.get("v", "")
    ok_v = (v == want)
    ok_c = (rep.get("c") == "%04x" % dispatch.crc16_ccitt(v.encode()))
    return ok_v, ok_c, v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True, help="before / after")
    ap.add_argument("--port", default=HOST_PORT)
    ap.add_argument("--runs", type=int, default=10)
    ap.add_argument("--interval", type=float, default=10.0)
    ap.add_argument("--timeout", type=float, default=20.0)
    ap.add_argument("--burst", type=int, default=3)
    ap.add_argument("--burst-gap", type=float, default=0.3)
    ap.add_argument("--burst-timeout", type=float, default=40.0)
    ap.add_argument("--poke", type=float, default=0.0,
                    help="send a bare newline every N s while waiting (0 = quiet)")
    ap.add_argument("--raw", action="store_true",
                    help="also record every console line, not just replies")
    ap.add_argument("--base-id", type=int, default=0)
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--reset", action="store_true",
                    help="root, 3 s, children, then --settle (same order as t03_run.py)")
    ap.add_argument("--settle", type=float, default=22.0)
    ap.add_argument("--log", required=True)
    ap.add_argument("--json", required=True)
    args = ap.parse_args()
    if args.port in dispatch.FORBIDDEN or args.port not in ALLOWED:
        sys.exit("refusing port %s" % args.port)
    base = args.base_id or (3000 if args.tag == "before" else 4000)
    logf = open(args.log, "w", encoding="utf-8")

    def log(line):
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    log("# T-10 probe tag=%s port=%s baud=115200 runs=%d interval=%.1f "
        "burst=%d gap=%.1f base_id=%d seed=%d reset=%s settle=%.0f"
        % (args.tag, args.port, args.runs, args.interval, args.burst,
           args.burst_gap, base, args.seed, args.reset, args.settle))
    if args.reset:
        subprocess.run(["esptool", "--port", args.port, "-b", "115200", "chip-id"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        time.sleep(3.0)
        for port in dispatch.ALLOWED - {args.port}:
            subprocess.run(["esptool", "--port", port, "-b", "115200", "chip-id"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        log("# reset done, settle %.0f s" % args.settle)
        time.sleep(args.settle)
    link = dispatch.Link(args.port)
    out = {"tag": args.tag, "port": args.port, "mac": link.mac,
           "runs": [], "burst": []}
    try:
        time.sleep(3.0)                      # opening the port resets the board
        link.pump(time.monotonic() + 0.5)

        for run in range(args.runs):         # ---- single, id-paired -------
            tid = base + run
            req, want, nbytes = one_request(tid, args.seed + run)
            assert nbytes <= 254, nbytes
            t0 = time.monotonic()
            link.send(req)
            log(">>> run=%d id=%d %dB t=0.000" % (run, tid, nbytes))
            got, stale = await_ids(link, [tid], args.timeout, t0, log, args.poke, args.raw)
            rec = {"run": run, "id": tid, "req_bytes": nbytes, "stale": stale}
            if tid in got:
                dt, rep = got[tid]
                ok_v, ok_c, v = check(rep, want)
                rec.update({"dt": dt, "ok": bool(ok_v and ok_c),
                            "value_ok": ok_v, "crc_ok": ok_c,
                            "got": v, "want": want, "via": rep.get("via")})
                log("    dt=%.3f s ok=%s value_ok=%s crc_ok=%s stale=%d"
                    % (dt, rec["ok"], ok_v, ok_c, stale))
            else:
                rec.update({"dt": None, "ok": None,
                            "note": "no reply within %.0f s (unknown, not 0)"
                            % args.timeout})
                log("    no reply within %.0f s - unknown, not 0 s" % args.timeout)
            out["runs"].append(rec)
            if run + 1 < args.runs:
                time.sleep(args.interval)

        if args.burst > 0:                   # ---- burst ------------------
            ids = [base + 500 + k for k in range(args.burst)]
            wants = {}
            t0 = time.monotonic()
            for k, tid in enumerate(ids):
                req, want, nbytes = one_request(tid, args.seed + 100 + k)
                wants[tid] = want
                link.send(req)
                log(">>> burst rank=%d id=%d %dB t=%.3f"
                    % (k, tid, nbytes, time.monotonic() - t0))
                time.sleep(args.burst_gap)
            got, stale = await_ids(link, ids, args.burst_timeout, t0, log, 0.0, args.raw)
            for k, tid in enumerate(ids):
                rec = {"rank": k, "id": tid, "stale": stale}
                if tid in got:
                    dt, rep = got[tid]
                    ok_v, ok_c, v = check(rep, wants[tid])
                    rec.update({"dt": dt, "ok": bool(ok_v and ok_c), "got": v})
                    log("    rank=%d dt=%.3f s ok=%s" % (k, dt, rec["ok"]))
                else:
                    rec.update({"dt": None, "ok": None, "note": "no reply"})
                    log("    rank=%d no reply within %.0f s" % (k, args.burst_timeout))
                out["burst"].append(rec)
    finally:
        link.close()

    singles = [r["dt"] for r in out["runs"] if r["dt"] is not None]
    oks = [r for r in out["runs"] if r["ok"] is True]
    summary = {"n_singles": len(out["runs"]), "n_replied": len(singles),
               "n_value_ok": len(oks)}
    if singles:
        summary.update({"median_s": round(statistics.median(singles), 3),
                        "max_s": round(max(singles), 3),
                        "min_s": round(min(singles), 3)})
    log("")
    log("# single: replies %d/%d, value+crc ok %d/%d, median %s s, max %s s"
        % (summary["n_replied"], summary["n_singles"], summary["n_value_ok"],
           summary["n_singles"], summary.get("median_s", "n/a"),
           summary.get("max_s", "n/a")))
    if out["burst"]:
        log("# burst: " + ", ".join(
            "rank%d=%s" % (r["rank"], "%.3f" % r["dt"] if r["dt"] is not None else "none")
            for r in out["burst"]))
    out["summary"] = summary
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    logf.close()


if __name__ == "__main__":
    main()
