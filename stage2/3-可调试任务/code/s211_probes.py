#!/usr/bin/env python3
"""s211_probes -- S2-11 item 2: a value the whitelist refuses must not kill the lane.

    python3 s211_probes.py --out ../实操测试数据/S2-11-probes.jsonl

S2-10 (cases.md 失败 28) found that `return 2**62` leaves both boards silent
for every later case until they are hard-reset.  The mechanism is in the
interpreter, not in the verdict rule:

  * `value_ok()` calls `mp_obj_get_int_maybe()` (s2_task.c:230), and that
    function *raises* OverflowError for an int that does not fit mp_int_t
    (py/obj.c:356-358, py/objint_mpz.c:437-439) -- 2**62 on a 32-bit board;
  * `value_ok()` is called outside every nlr handler (s2_task.c:708/713/738);
  * the embed port's `nlr_jump_fail()` is `for (;;) {}` (port/embed_util.c:97),
    so an uncaught exception spins at priority 8 on core 0 instead of
    resetting: the lanes go quiet and the watchdog never fires.

So the probe set is not "does 2**62 get rejected" alone.  After every probe a
known-good bank case must still answer PASS: that is the lane being alive, and
it is the part that was missing from S2-10's run.  `--limit N` stops after N
probes so a red run can be produced in a minute.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import s210_live as L          # noqa: E402
import task_model              # noqa: E402
import task_pack               # noqa: E402
from bank import tasks as bank  # noqa: E402

TID = 120                      # one task id per probe: TID + index
ALIVE_TID = 1                  # the known-good bank case (task 1 / case 0)


def probe_src(body):
    return "def f():\n%s\n" % body


# (label, source, what the whitelist should say about the value)
PROBES = [
    ("2^62-1", probe_src("    return 2**62 - 1"), "REJECTED"),
    ("2^62", probe_src("    return 2**62"), "REJECTED"),
    ("-2^62", probe_src("    return -(2**62)"), "REJECTED"),
    ("2^63-1", probe_src("    return 2**63 - 1"), "REJECTED"),
    ("-2^63", probe_src("    return -(2**63)"), "REJECTED"),
    ("2^63", probe_src("    return 2**63"), "REJECTED"),
    ("2^62*4", probe_src("    return 2**62 * 4"), "REJECTED"),
    ("2^100", probe_src("    return 2**100"), "REJECTED"),
    ("long-str", probe_src("    return 'x' * 300"), "REJECTED"),
    ("deep-nest", probe_src("    return [[[[[1]]]]]"), "REJECTED"),
    ("many-items", probe_src("    return [0] * 65"), "REJECTED"),
    ("self-ref", probe_src("    a = []\n    a.append(a)\n    return a"),
     "REJECTED"),
    ("big-arg", "def f(x):\n    return x\n", "REJECTED"),
]


def model_row(src, cid, args=()):
    return task_model.run_case(src, "f", list(args), 0, cid, 2.0)


class Console(object):
    """A unit's own USB console, read while the case runs.

    The staged log is how the failure is localised: "S8 done rc=-1" means the
    call raised (so the verdict rule never ran); a probe that logs S8 and then
    goes quiet died *after* the call, inside value inspection.
    """

    def __init__(self, port):
        import serial
        self.ser = serial.Serial(port, 115200, timeout=0.05)
        self.lines = []

    def drain(self, seconds):
        import time
        end = time.time() + seconds
        while time.time() < end:
            raw = self.ser.readline()
            if raw:
                t = raw.decode("ascii", "replace").rstrip()
                if t:
                    self.lines.append(t)

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass


def stage_of(lines):
    """-> ('raised'|'quiet_after_call'|'returned', last stage line)."""
    last = None
    for ln in lines:
        if "s2task:" in ln:
            last = ln.split("s2task: ")[-1]
    if last is None:
        return "no_log", None
    if last.startswith("S8 done"):
        return ("raised" if "rc=-1" in last else "returned"), last
    if last.startswith("S7 call"):
        return "quiet_after_call", last
    return "before_call", last


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-11 lane-alive probes")
    ap.add_argument("--out", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-11-probes.jsonl"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--console", default=L.UNIT["A"],
                    help="unit A's own USB console, captured per probe")
    ap.add_argument("--no-console", action="store_true")
    ap.add_argument("--gap", type=float, default=0.15,
                    help="seconds between frames: the coordinator forwards at "
                         "8 frames/s, a burst is dropped, not queued")
    args = ap.parse_args(argv)
    if not task_model.available():
        print("model missing: %s" % task_model.model_path(), file=sys.stderr)
        return 2

    link = L.Link(L.COORD)
    runner = L.Runner(link, {}, verbose=False)
    con = None if args.no_console else Console(args.console)
    rows = []
    try:
        link.drain(0.5)
        if con is not None:
            con.drain(0.2)
        if not runner.select_target("X"):
            raise SystemExit("coordinator did not answer MTT|X")
        for i, (label, src, want) in enumerate(PROBES):
            if args.limit and i >= args.limit:
                break
            tid = TID + i
            # big-arg carries the value in the *case payload*, which is where
            # the whitelist is applied before the call; every other probe
            # returns the value from inside the task.  `args` is the argument
            # *list* -- the probe sources take no parameters, so it is empty;
            # a stray argument would make every row a TypeError and hide the
            # value path behind the wrong exception (measured 16:5x).
            case_args = [2 ** 62] if label == "big-arg" else []
            case = dict(case_id=0, args=case_args, expect=None)
            task = dict(task_id=tid, entry="f", src=src, cases=[case])
            mrow = model_row(src, 0, case_args)
            src_frames, case_frames = L.split_frames(task_pack.pack_task(task))
            if con is not None:
                con.lines = []
            for f in src_frames:
                runner.link.send(f)
                time.sleep(args.gap)
            mtx = None
            for _try in range(3):
                for f in case_frames[0][1]:
                    runner.link.send(f)
                    time.sleep(args.gap)
                mtx = runner.wait_mtx(tid, 0)
                # One board silent is a lost frame, not a verdict: the pair
                # rule turns it into ERROR (S2-05's rule), and the convention
                # everywhere else is to resend the same case before believing
                # it.  A repeat cannot create a second answer on either board.
                if mtx is not None and mtx["va"] != "-" and mtx["vb"] != "-":
                    break
                time.sleep(0.3)
            if con is not None:
                con.drain(1.5)
            stage, last_stage = (stage_of(con.lines) if con is not None
                                 else ("no_log", None))
            # The lane must still answer a known-good case afterwards.
            alive = runner.run_one_case(ALIVE_TID, "ref",
                                        bank.TASKS[ALIVE_TID]["ref"])
            rows.append(dict(
                label=label, probe_src=src, want=want, stage=stage,
                last_stage=last_stage,
                model_verdict=mrow.get("verdict"),
                model_repr=mrow.get("got_repr"),
                final=None if mtx is None else mtx["final"],
                va=None if mtx is None else mtx["va"],
                vb=None if mtx is None else mtx["vb"],
                board_sha=None if mtx is None else mtx["got_sha"],
                agree_verdict=(mtx is not None and
                               mrow.get("verdict") == mtx["final"]),
                lane_alive=(alive.get("final") == "PASS"),
                alive_row=dict(final=alive.get("final"),
                               va=alive.get("va"), vb=alive.get("vb")),
            ))
            print("%-10s model=%-9s A=%-9s B=%-9s stage=%-16s alive=%s" % (
                label, mrow.get("verdict"), rows[-1]["va"], rows[-1]["vb"],
                stage, "PASS" if rows[-1]["lane_alive"] else "NO"), flush=True)
            if not rows[-1]["lane_alive"]:
                print("lane is dead after %s; stopping" % label, flush=True)
                break
    finally:
        link.close()
        if con is not None:
            con.close()

    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    summary = dict(
        probes=len(rows),
        rejected_and_agreed=sum(1 for r in rows
                                if r["final"] == "REJECTED" and
                                r["agree_verdict"]),
        lane_alive=sum(1 for r in rows if r["lane_alive"]),
        crashed_at=[r["label"] for r in rows if not r["lane_alive"]],
        jsonl=os.path.abspath(args.out))
    print(json.dumps(summary, indent=1, sort_keys=True))
    ok = (summary["probes"] == len(PROBES) and
          summary["rejected_and_agreed"] == len(PROBES) and
          summary["lane_alive"] == len(PROBES))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
