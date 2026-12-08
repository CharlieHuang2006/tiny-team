#!/usr/bin/env python3
"""s209_board_client -- run the whole bank on ONE board, and compare it with
the Mac reference dry-run.

    python3 s209_board_client.py --unit A --out ../实操测试数据/S2-09-board-A.jsonl

The board is reached the way 框架.md §11.1 says: MT* frames go to the
coordinator's console, the coordinator forwards them to the unit picked by
`MTT|A` / `MTT|B`, and the board's MTR/MTB answers are printed back verbatim.

Every row is compared with `S2-08-dryrun.jsonl` on **verdict and got_repr**
byte for byte.  The first metric is unchanged: a bug solution that scores PASS
on the board is a failure of this ticket, not a detail.

Nothing here writes to the board's flash, card or NVS: it only speaks the task
wire.  Ports: the coordinator console; the two board ports are never opened.
"""
import argparse
import json
import os
import select
import sys
import termios
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import task_pack  # noqa: E402
from bank import tasks as bank  # noqa: E402

COORD = "/dev/cu.usbserial-COORD"
ALLOWED = {COORD}
FORBIDDEN = {"/dev/cu.usbmodem-X"}

PACE_S = 0.14          # the coordinator forwards 8 frames/s (fwd_take)
DEADLINE_S = 8.0       # one case: send -> MTR + MTB


class Link(object):
    """One serial port, non-blocking, line oriented (same shape as bb_dump's)."""

    def __init__(self, port, baud=115200):
        if port in FORBIDDEN or port not in ALLOWED:
            raise SystemExit("refusing port %s" % port)
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        sp = getattr(termios, "B%d" % baud)
        a = termios.tcgetattr(self.fd)
        a[0] = 0
        a[1] = 0
        a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        a[3] = 0
        a[4] = sp
        a[5] = sp
        termios.tcsetattr(self.fd, termios.TCSANOW, a)
        self.buf = b""

    def close(self):
        os.close(self.fd)

    def write(self, data):
        view = memoryview(data)
        deadline = time.monotonic() + 10.0
        while view:
            try:
                view = view[os.write(self.fd, view):]
            except BlockingIOError:
                select.select([self.fd], [], [], 0.02)
                if time.monotonic() > deadline:
                    raise TimeoutError("serial write stalled")

    def drain(self, seconds):
        end = time.monotonic() + seconds
        out = []
        while time.monotonic() < end:
            out.extend(self.read_lines(0.05))
        return out

    def read_lines(self, timeout=0.0):
        r, _, _ = select.select([self.fd], [], [], timeout)
        if r:
            try:
                chunk = os.read(self.fd, 8192)
            except (BlockingIOError, OSError):
                chunk = b""
            self.buf += chunk
        out = []
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            out.append(line.decode("utf-8", "replace").rstrip("\r"))
        return out

    def send(self, line):
        self.write((line + "\n").encode("ascii"))
        time.sleep(PACE_S)


def split_frames(frames):
    """frames() output -> (source frames, [(case_id, [case frames]), ...])."""
    src = [f for f in frames if f.startswith("MTU|") or f.startswith("MTS|")]
    order, cases = [], {}
    for f in frames:
        if f.startswith("MTC|"):
            cid = int(f.split("|")[2])
            order.append(cid)
            cases[cid] = [f]
        elif f.startswith("MCS|"):
            cases[int(f.split("|")[2])].append(f)
    return src, [(cid, cases[cid]) for cid in order]


def wait_reply(link, tid, cid, deadline=DEADLINE_S):
    """Collect the MTR + MTB shards of one case.  -> (row|None, rtt, rebooted)."""
    t0 = time.monotonic()
    got, rebooted = [], False
    while time.monotonic() - t0 < deadline:
        for line in link.read_lines(0.1):
            if line.startswith("MTR|") or line.startswith("MTB|"):
                f = line.split("|")
                if len(f) > 2 and f[1] == str(tid) and f[2] == str(cid):
                    got.append(line)
                continue
            if line.startswith("MPYBOOT|") or "chaos-run" in line:
                rebooted = True
        if any(l.startswith("MTR|") for l in got):
            # collect the shards the header announced, then stop: waiting a
            # fixed 0.6 s for every case cost more than the cases themselves.
            want = 0
            for l in got:
                if l.startswith("MTR|"):
                    want = int(l.split("|")[7])
            end = time.monotonic() + 0.6
            while time.monotonic() < end:
                have = sum(len(l.split("|")[5]) for l in got
                           if l.startswith("MTB|"))
                if want <= 0 or have * 3 // 4 >= want:
                    break
                got += [l for l in link.read_lines(0.05)
                        if l.startswith("MTB|")]
            break
    rtt = int((time.monotonic() - t0) * 1000)
    if not any(l.startswith("MTR|") for l in got):
        return None, rtt, rebooted
    try:
        return task_pack.parse_reply(got), rtt, rebooted
    except ValueError as e:
        return {"parse_error": str(e)}, rtt, rebooted


def load_dryrun(path):
    rows = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            rows[(r["task_id"], r["solution"], r["case_id"])] = r
    return rows



def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit", required=True, choices=["A", "B"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", default=COORD)
    ap.add_argument("--dryrun", default=os.path.join(
        HERE, "..", "实操测试数据", "S2-08-dryrun.jsonl"))
    ap.add_argument("--tasks", default="", help="comma list, for a smoke run")
    ap.add_argument("--deadline", type=float, default=DEADLINE_S)
    args = ap.parse_args(argv)

    want = load_dryrun(args.dryrun)
    only = set(int(x) for x in args.tasks.split(",") if x)
    link = Link(args.port)
    rows, mismatches, bug_pass = [], [], []
    started = time.time()
    try:
        link.drain(1.0)
        ok = False
        for attempt in range(6):
            link.send("MTT|%s" % args.unit)
            for _ in range(8):
                for line in link.read_lines(0.15):
                    if line.strip() == "MTT|%s" % args.unit:
                        ok = True
            if ok:
                break
        if not ok:
            print("coordinator did not confirm MTT|%s" % args.unit,
                  file=sys.stderr)
            return 2

        for tid in sorted(bank.TASKS):
            if only and tid not in only:
                continue
            for _t, name, src, _exp in [s for s in bank.solutions()
                                        if s[0] == tid]:
                sys.stderr.write("[%s] task %d %-16s\n" % (args.unit, tid, name))
                sys.stderr.flush()
                task = bank.task_dict(tid, src)
                src_frames, case_frames = split_frames(
                    task_pack.pack_task(task))
                for f in src_frames:
                    link.send(f)
                for cid, frs in case_frames:
                    for f in frs:
                        link.send(f)
                    row, rtt, rebooted = wait_reply(link, tid, cid,
                                                    args.deadline)
                    if row is None and rebooted:
                        # the board reset (watchdog path): the source is RAM,
                        # so it has to be sent again before the case.
                        for f in src_frames + frs:
                            link.send(f)
                        row, rtt2, _ = wait_reply(link, tid, cid, args.deadline)
                        rtt += rtt2
                    exp_row = want.get((tid, name, cid), {})
                    got_v = None if row is None else row.get("verdict")
                    got_g = None if row is None else row.get("got_repr")
                    same = (got_v == exp_row.get("verdict")
                            and got_g == exp_row.get("got_repr"))
                    out = {
                        "task_id": tid, "solution": name, "case_id": cid,
                        "expect_verdict": exp_row.get("verdict"),
                        "expect_got": exp_row.get("got_repr"),
                        "verdict": got_v, "got_repr": got_g,
                        "same": same, "rtt_ms": rtt,
                        "ms": None if row is None else row.get("ms"),
                        "exc_type": None if row is None else row.get("exc_type"),
                        "rebooted": rebooted,
                    }
                    rows.append(out)
                    if not same:
                        mismatches.append(out)
                    if got_v == "PASS" and exp_row.get("verdict") != "PASS":
                        bug_pass.append(out)
    finally:
        link.close()

    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    summary = {
        "unit": args.unit, "rows": len(rows),
        "identical": sum(1 for r in rows if r["same"]),
        "mismatch": len(mismatches),
        "bug_pass": len(bug_pass),
        "no_reply": sum(1 for r in rows if r["verdict"] is None),
        "reboots": sum(1 for r in rows if r["rebooted"]),
        "seconds": round(time.time() - started, 1),
        "mismatches": mismatches[:20],
        "bug_pass_rows": bug_pass[:20],
    }
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0 if not mismatches and not bug_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())

