#!/usr/bin/env python3
"""s210_live -- S2-10: the whole bank on **both** boards, one result per case,
and the result on the card.

    python3 s210_live.py --mode bank --out ../实操测试数据/S2-10-live.jsonl

The wire is S2-09's, with one change at the coordinator (框架.md §12): task
frames are broadcast, and the two MTR replies are paired into one result.
Per case the Mac sends MTC+MCS once and receives:

    MTX|<task>|<case>|<final>|<va>|<vb>|<got_sha>|<run>     the paired result
    MTFR|<task>|<case>|<run>|<seq|->                        B's chain receipt

`--mode` picks what is being measured; every mode speaks the same wire:

    bank      the 282-row double run (plus bb_live heartbeats if
              --heartbeat-every N is given: Gary's S2-09 finding 4)
    dropA     reset A three times: final must be ERROR with va=-
    dropB     reset B three times: no receipt, no record, and B's own boot
              line must be *after* the case -- i.e. the reset happened before
              B could answer (S2-07 boundary 1)
    dedup     the same solution sent three times: one record per case
    spoof     three hand-written MTF frames on the Mac's serial port: E_SPOOF
    hang      one task that swallows the 200 ms interrupt, on A only: the
              board resets itself, the next double run works
    mismatch  RUN_MISMATCH injection (MTM|A|1 bytes, MTM|A|2 verdict)

Only the three whitelisted ports are opened; /dev/cu.usbmodem-X is refused
even if passed.  Nothing here writes flash, NVS or the card's filesystem.
"""
import argparse
import base64
import json
import os
import select
import subprocess
import sys
import termios
import time
import fcntl

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import task_pair   # noqa: E402
import task_pack   # noqa: E402
from bank import tasks as bank  # noqa: E402

COORD = "/dev/cu.usbserial-COORD"
UNIT = {"A": "/dev/cu.usbmodem-A", "B": "/dev/cu.usbmodem-B"}
ALLOWED = {COORD} | set(UNIT.values())
FORBIDDEN = {"/dev/cu.usbmodem-X"}

PACE_S = 0.20            # the coordinator forwards 8 frames/s (burst 12); S2-10
                         # saw dropped shards at 0.14 s, which is 7.1 frames/s
                         # sitting on the budget: a dropped MTS leaves the board
                         # with half a source and it answers nothing
MTX_DEADLINE_S = 8.0     # case -> paired result
RECEIPT_S = 3.0          # B's receipt window (框架.md §6)
DRY = os.path.join(HERE, "..", "实操测试数据", "S2-08-dryrun.jsonl")


class Link(object):
    """One serial port, non-blocking, line oriented."""

    def __init__(self, port, baud=115200):
        if port in FORBIDDEN or port not in ALLOWED:
            raise SystemExit("refusing port %s" % port)
        self.port = port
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
        self.lines = []          # everything read, in order, with a timestamp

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
            txt = line.decode("utf-8", "replace").rstrip("\r")
            out.append(txt)
            self.lines.append((time.monotonic(), txt))
        return out

    def drain(self, seconds):
        end = time.monotonic() + seconds
        out = []
        while time.monotonic() < end:
            out.extend(self.read_lines(0.05))
        return out

    def send(self, line):
        self.write((line + "\n").encode("ascii"))
        time.sleep(PACE_S)

    def reset_pulse(self):
        """RTS/DTR pulse on this port (the T-18 method: esptool would take the
        port and could leave the board in DOWNLOAD)."""
        TIOCMBIS, TIOCMBIC, TIOCM_DTR, TIOCM_RTS = 0x8004746C, 0x8004746B, 2, 4
        fcntl.ioctl(self.fd, TIOCMBIC, TIOCM_RTS | TIOCM_DTR)
        time.sleep(0.1)
        fcntl.ioctl(self.fd, TIOCMBIS, TIOCM_RTS | TIOCM_DTR)
        time.sleep(0.1)
        fcntl.ioctl(self.fd, TIOCMBIC, TIOCM_RTS | TIOCM_DTR)
        time.sleep(0.1)
        fcntl.ioctl(self.fd, TIOCMBIS, TIOCM_RTS | TIOCM_DTR)


def split_frames(frames):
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


def load_dryrun(path=DRY):
    rows = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                r = json.loads(line)
                rows[(r["task_id"], r["solution"], r["case_id"])] = r
    return rows


def expect_sha(row):
    return task_pair.got_sha(row.get("got_repr"))



class HeartbeatIds(object):
    """Message ids that never repeat across runs.

    B de-duplicates heartbeats by msg id ("a retry cannot write twice"), and a
    counter that starts at 1 every run therefore collides with the previous
    run: S2-10's first 282-row run sent ids 1..15, only 6 reached the card and
    the other 9 were suppressed as "already seen" -- they were acked, so the
    Mac saw no loss at all.  Ids start at the epoch second now.
    """

    def __init__(self):
        self.next = int(time.time()) % 100000000 + 1

    def take(self):
        v = self.next
        self.next += 1
        return v


class Runner(object):
    """The Mac half of the double run: frames out, MTX/MTFR in, one row each."""

    def __init__(self, link, dryrun, deadline=MTX_DEADLINE_S, verbose=True,
                 sink=None):
        self.link = link
        self.dry = dryrun
        self.deadline = deadline
        self.rows = []
        self.hb = []                 # heartbeats sent (msg id + payload)
        self.pending = []            # MTFR read while waiting for something else
        self.next_msg = 1
        self.verbose = verbose
        self.sink = sink             # optional append-jsonl: a stall loses one row
        self.hb_ids = HeartbeatIds()
        self.next_msg = self.hb_ids.take()

    def _note(self, line):
        if line.startswith("MTFR|"):
            try:
                self.pending.append(task_pair.parse_receipt(line))
            except ValueError:
                pass

    def select_target(self, tgt="X"):
        for _ in range(6):
            self.link.send("MTT|%s" % tgt)
            end = time.monotonic() + 1.2
            while time.monotonic() < end:
                for ln in self.link.read_lines(0.15):
                    if ln.strip() == "MTT|%s" % tgt:
                        return True
        return False

    def chain_seq(self, timeout=3.0):
        self.link.send("BBQ|0|0")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for ln in self.link.read_lines(0.1):
                self._note(ln)
                if ln.startswith("BBS|"):
                    return int(ln.split("|")[1])
        return None

    # -- heartbeat: the same BB1 frame bb_live sends, on this one port ------
    def heartbeat(self, retries=3):
        msg = self.hb_ids.take()
        payload = "S2-10|hb|%d|%d" % (msg, int(time.time() * 1000))
        data = payload.encode()
        chunks = [data[i:i + 128] for i in range(0, len(data), 128)] or [b""]
        frames = ["BB1|%d|%d|0|0|%d|%d|%s"
                  % (msg, int(time.time() * 1000), i, len(chunks),
                     base64.b64encode(ch).decode("ascii"))
                  for i, ch in enumerate(chunks)]
        for _ in range(retries):
            for f in frames:
                self.link.send(f)
            end = time.monotonic() + 2.5
            while time.monotonic() < end:
                for ln in self.link.read_lines(0.1):
                    self._note(ln)
                    if ln.startswith("BBA|%d|" % msg):
                        self.hb.append(dict(msg=msg, payload=payload,
                                            ack=ln, acked=True))
                        return True
        self.hb.append(dict(msg=msg, payload=payload, ack=None, acked=False))
        return False

    def wait_mtx(self, tid, cid):
        end = time.monotonic() + self.deadline
        found = None
        while time.monotonic() < end:
            for ln in self.link.read_lines(0.1):
                if ln.startswith("MTX|"):
                    try:
                        row = task_pair.parse_mtx(ln)
                    except ValueError:
                        continue
                    if row["task_id"] == tid and row["case_id"] == cid:
                        found = row
                    continue
                # Every other line still matters: the receipt usually arrives
                # in the same read chunk as the result (S2-10 measured 0-1 ms
                # apart), and returning on MTX used to throw it away -- the
                # row then said "unlogged" while the receipt was on the wire.
                self._note(ln)
            if found is not None:
                return found
        return None

    def wait_receipt(self, tid, cid, run, timeout=RECEIPT_S):
        for i, r in enumerate(self.pending):
            if (r["task_id"], r["case_id"], r["run"]) == (tid, cid, run):
                return self.pending.pop(i)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            for ln in self.link.read_lines(0.1):
                if not ln.startswith("MTFR|"):
                    continue
                self._note(ln)
                for i, r in enumerate(self.pending):
                    if (r["task_id"], r["case_id"], r["run"]) == (tid, cid, run):
                        return self.pending.pop(i)
        return None

    def run_case(self, tid, cid, frames, name, run, retries=2, prelude=None):
        # The clock starts before the first frame leaves: the pacing sleep after
        # the last write would otherwise hide the whole send behind a 0 ms rtt.
        t0 = time.monotonic()
        for f in frames:
            self.link.send(f)
        mtx = self.wait_mtx(tid, cid)
        tries = 0
        while mtx is None and tries < retries:
            # No MTX at all means the coordinator saw nobody (or the frame was
            # lost).  That is a transport fact, not a verdict, so it is retried
            # -- and the retry is recorded in the row.  The source frames go
            # again too: a board that reset in between has forgotten the source,
            # and resending only the case could never bring it back.
            tries += 1
            time.sleep(0.3)          # let the runner drain its frame queue first
            for f in (prelude or []):
                self.link.send(f)
            for f in frames:
                self.link.send(f)
            mtx = self.wait_mtx(tid, cid)
        rtt = int((time.monotonic() - t0) * 1000)
        rec = None
        receipt_ms = None
        if mtx is not None:
            t1 = time.monotonic()
            rec = self.wait_receipt(tid, cid, mtx["run"], RECEIPT_S)
            if rec:
                receipt_ms = int((time.monotonic() - t1) * 1000)
        exp = self.dry.get((tid, name, cid), {})
        got_sha = None if mtx is None else mtx["got_sha"]
        row = dict(
            task_id=tid, solution=name, case_id=cid, run=run,
            expect_verdict=exp.get("verdict"), expect_sha=expect_sha(exp),
            final=None if mtx is None else mtx["final"],
            va=None if mtx is None else mtx["va"],
            vb=None if mtx is None else mtx["vb"],
            got_sha=got_sha,
            same_verdict=(mtx is not None and mtx["final"] == exp.get("verdict")),
            same_sha=(mtx is not None and got_sha == expect_sha(exp)),
            bb_seq=None if rec is None else rec["seq"],
            unlogged=(mtx is not None and rec is None),
            retries=tries,
            rtt_ms=rtt, receipt_ms=receipt_ms,
        )
        self.rows.append(row)
        if self.sink is not None:
            self.sink.write(json.dumps(row, sort_keys=True) + "\n")
            self.sink.flush()
        if self.verbose:
            sys.stderr.write("[%2d %-14s c%d] %-12s %s%s\n" % (
                tid, name, cid, row["final"], row["bb_seq"],
                " UNLOGGED" if row["unlogged"] else ""))
            sys.stderr.flush()
        return row

    def run_one_case(self, tid, name, src, case_index=0):
        """One (task, solution, case) -- the unit the injection modes need."""
        task = bank.task_dict(tid, src=src)
        # S2-11 item 4: every dispatch gets its own run id, so a repeated
        # dispatch is a new row on the card and a resend of *this* dispatch is
        # not (task_pair.run_id is now per dispatch).
        run = task_pair.run_id(src)
        task["run"] = run
        src_frames, case_frames = split_frames(task_pack.pack_task(task))
        for f in src_frames:
            self.link.send(f)
        cid, frs = case_frames[case_index]
        return self.run_case(tid, cid, frs, name, run, prelude=src_frames)

    def run_solution(self, tid, name, src):
        task = bank.task_dict(tid, src=src)
        run = task_pair.run_id(src)
        task["run"] = run
        src_frames, case_frames = split_frames(task_pack.pack_task(task))
        for f in src_frames:
            self.link.send(f)
        for cid, frs in case_frames:
            self.run_case(tid, cid, frs, name, run, prelude=src_frames)


def wait_boot(link, timeout):
    """-> (t, line) for the board's own MPYBOOT banner, or (None, None)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for ln in link.read_lines(0.1):
            if ln.startswith("MPYBOOT|") or "chaos-run" in ln:
                return time.monotonic(), ln
    return None, None


def mode_bank(runner, args):
    started = time.time()
    done = 0
    for tid in sorted(bank.TASKS):
        if args.tasks and tid not in args.tasks:
            continue
        for _t, name, src, _exp in [s for s in bank.solutions() if s[0] == tid]:
            runner.run_solution(tid, name, src)
            done += 1
            if args.heartbeat_every and done % args.heartbeat_every == 0:
                runner.heartbeat()
    return dict(seconds=round(time.time() - started, 1), solutions=done)


def reset_board(port):
    """Power-cycle without the power: esptool's ROM + hard reset.

    RTS/DTR is not wired to EN on these S3 boards (bb_powercut.py:37 learned
    this in S2-06), so the port is closed and esptool does the reset.  The port
    must be free: esptool opens it exclusively.
    """
    subprocess.run(["esptool", "--port", port, "-b", "115200",
                    "--before", "default_reset", "--after", "hard_reset",
                    "chip-id"], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=30, check=False)


def mode_drop(runner, args, unit):
    """Reset one board and immediately run one case: who answers, who does not."""
    out = []
    raw = []                     # (monotonic, source, line) -- the evidence
    src = bank.TASKS[1]["ref"]
    for _ in range(3):
        # Each drop is a *dispatch* (S2-11 item 4): new run id, new MTU, so the
        # card gets three rows even though the source and the case are the same.
        task = bank.task_dict(1, src=src)
        run = task_pair.run_id(src)
        task["run"] = run
        src_frames, case_frames = split_frames(task_pack.pack_task(task))
        cid, frs = case_frames[args.case]
        seq0 = runner.chain_seq()
        raw.append((time.monotonic(), "mac", "reset %s via esptool" % unit))
        reset_board(UNIT[unit])
        t_reset = time.monotonic()
        board = Link(UNIT[unit])
        try:
            for f in src_frames:
                runner.link.send(f)
            row = runner.run_case(1, cid, frs, "ref", run, retries=0,
                                  prelude=src_frames)
            t_mtx = time.monotonic()
            t_boot, boot_line = wait_boot(board, args.boot_wait)
        finally:
            board.close()
        seq1 = runner.chain_seq()
        row["reset_epoch"] = t_reset
        row["boot_line"] = boot_line
        row["boot_after_reset_s"] = (None if t_boot is None
                                     else round(t_boot - t_reset, 2))
        row["mtx_before_boot_s"] = (None if t_boot is None
                                    else round(t_boot - t_mtx, 2))
        row["chain_before"] = seq0
        row["chain_after"] = seq1
        row["chain_added"] = (None if seq0 is None or seq1 is None
                              else seq1 - seq0)
        out.append(row)
        # The raw lines are the proof: the coordinator's own view of who never
        # answered, and the board's own boot banner.
        for t, ln in board.lines:
            raw.append((t, unit, ln))
        for t, ln in runner.link.lines:
            if ln.startswith("MT") or ln.startswith("[mt]"):
                raw.append((t, "coord", ln))
        runner.link.lines[:] = []
        time.sleep(2.0)
    if args.out:
        t0 = raw[0][0] if raw else 0.0
        with open(args.out + ".raw", "w", encoding="utf-8") as f:
            f.write("# t is seconds from the first reset; source = coord/unit/mac\n")
            for t, srcname, ln in raw:
                f.write("%8.3f %-5s %s\n" % (t - t0, srcname, ln))
    return dict(unit=unit, resets=len(out),
                error=sum(1 for r in out if r["final"] == "ERROR"),
                absent=sum(1 for r in out
                           if r["va"] == "-" or r["vb"] == "-"),
                unlogged=sum(1 for r in out if r["unlogged"]))


def mode_dedup(runner, args):
    """Three *dispatches* of the same solution -> three rows (S2-11 item 4).

    S2-10 called this "dedup" and expected +0: back then the run id was the
    source sha, so a second dispatch was indistinguishable from a resend.  It
    is not a resend -- it is a new dispatch -- and the black box records
    events.  `mode_dedup_new` is the resend half (one dispatch, three sends,
    +1).
    """
    src = bank.TASKS[1]["ref"]
    seq0 = runner.chain_seq()
    for _ in range(3):
        runner.run_solution(1, "ref", src)
    seq1 = runner.chain_seq()
    return dict(chain_before=seq0, chain_after=seq1,
                added=None if seq0 is None or seq1 is None else seq1 - seq0)


def mode_dedup_new(runner, args):
    """The ticket's wording: one *task* sent three times -> one record.

    The bank is already on the chain by the time this runs, so re-sending a bank
    solution can only prove "0 new records".  A synthetic task that no previous
    run has touched proves the positive half: three sends, chain +1, and all
    three receipts carry that one seq.
    """
    src = "def f(x):\n    return x + 1\n"
    task = dict(task_id=93, entry="f", src=src,
                cases=[dict(case_id=0, args=[41], expect=42)])
    run = task_pair.run_id(src)
    task["run"] = run            # one dispatch, resent three times
    src_frames, case_frames = split_frames(task_pack.pack_task(task))
    seqs = []
    seq0 = runner.chain_seq()
    for _ in range(3):
        for f in src_frames:
            runner.link.send(f)
        row = runner.run_case(93, 0, case_frames[0][1], "synthetic", run,
                              prelude=src_frames)
        seqs.append((row["final"], row["bb_seq"], row["unlogged"]))
    seq1 = runner.chain_seq()
    return dict(chain_before=seq0, chain_after=seq1,
                added=None if seq0 is None or seq1 is None else seq1 - seq0,
                sends=seqs,
                one_seq=len(set(s[1] for s in seqs)) == 1 and seqs[0][1] is not None)


def mode_spoof(runner, args):
    seq0 = runner.chain_seq()
    fake = task_pair.build_mtf(1, 1, "PASS", "PASS", "PASS",
                               task_pair.got_sha("0"), "deadbeefdeadbeef")
    for _ in range(3):
        runner.link.send(fake)
    end = time.monotonic() + 4.0
    spoofs = 0
    while time.monotonic() < end:
        for ln in runner.link.read_lines(0.1):
            if ln.startswith("E_SPOOF|serial|MT|"):
                spoofs += 1
    seq1 = runner.chain_seq()
    return dict(chain_before=seq0, chain_after=seq1, spoofs=spoofs,
                added=None if seq0 is None or seq1 is None else seq1 - seq0,
                line=fake)


def _bank_cases(limit):
    """-> [(tid, name, src, case_index)] in bank order, at most `limit`."""
    out = []
    for tid in sorted(bank.TASKS):
        for _t, name, src, _exp in [s for s in bank.solutions() if s[0] == tid]:
            for i in range(len(bank.TASKS[tid]["cases"])):
                out.append((tid, name, src, i))
                if len(out) >= limit:
                    return out
    return out


def mode_mismatch(runner, args):
    """RUN_MISMATCH injection >= N: MTM|A|<1|2> changes only what the
    coordinator reports (one nibble of got_sha, or the verdict); the task
    bytes and both boards' work are untouched."""
    out = []
    for n, (tid, name, src, ci) in enumerate(_bank_cases(args.mismatch_count)):
        how = "1" if n % 2 == 0 else "2"
        seq0 = runner.chain_seq()
        runner.link.send("MTM|A|%s" % how)
        row = runner.run_one_case(tid, name, src, ci)
        runner.link.send("MTM|A|0")
        time.sleep(0.2)
        seq1 = runner.chain_seq()
        row.update(inject=how, chain_before=seq0, chain_after=seq1,
                   chain_added=(None if seq0 is None or seq1 is None
                                else seq1 - seq0))
        out.append(row)
    return dict(injections=len(out),
                ran_as_mismatch=sum(1 for r in out
                                    if r["final"] == task_pair.MISMATCH),
                chained=sum(1 for r in out if (r["chain_added"] or 0) == 1))


HANG_SRC = ("def f(x):\n"
            "    while 1:\n"
            "        try:\n"
            "            while 1:\n"
            "                pass\n"
            "        except:\n"
            "            pass\n")


def mode_hang(runner, args):
    """One board swallows the 200 ms interrupt -> the runner resets it; the
    very next double run must be a normal row."""
    board = Link(UNIT["A"])
    board.drain(0.5)
    out = dict(reset_seen=False, boot_line=None, recovered=False, row=None)
    try:
        runner.select_target("A")
        task = dict(task_id=91, entry="f", src=HANG_SRC,
                    cases=[dict(case_id=0, args=[1], expect=0)])
        for f in task_pack.pack_task(task):
            runner.link.send(f)
        t0 = time.monotonic()
        t_boot, boot_line = wait_boot(board, args.boot_wait)
        out["reset_seen"] = t_boot is not None
        out["boot_line"] = boot_line
        out["boot_after_s"] = None if t_boot is None else round(t_boot - t0, 2)
        time.sleep(2.0)
        runner.select_target("X")
        row = runner.run_one_case(1, "ref", bank.TASKS[1]["ref"], 0)
        out["row"] = row
        out["recovered"] = bool(row["same_verdict"] and row["same_sha"] and
                                not row["unlogged"])
    finally:
        board.close()
    return out

MODES = dict(bank=lambda r, a: mode_bank(r, a),
             dropA=lambda r, a: mode_drop(r, a, "A"),
             dropB=lambda r, a: mode_drop(r, a, "B"),
             dedup=lambda r, a: mode_dedup(r, a),
             dedupnew=lambda r, a: mode_dedup_new(r, a),
             spoof=lambda r, a: mode_spoof(r, a),
             mismatch=lambda r, a: mode_mismatch(r, a),
             hang=lambda r, a: mode_hang(r, a))


def summarize(rows):
    """The numbers the ticket asks for, all derived from the rows themselves."""
    finals = {}
    for r in rows:
        key = "no_reply" if r["final"] is None else r["final"]
        finals[key] = finals.get(key, 0) + 1
    rtts = sorted(r["rtt_ms"] for r in rows)
    return dict(
        rows=len(rows),
        finals=finals,
        same_verdict=sum(1 for r in rows if r["same_verdict"]),
        same_sha=sum(1 for r in rows if r["same_sha"]),
        mismatch=sum(1 for r in rows if r["final"] == task_pair.MISMATCH),
        unlogged=sum(1 for r in rows if r["unlogged"]),
        bb_seq_missing=sum(1 for r in rows if r["bb_seq"] is None),
        rtt_ms_median=None if not rtts else rtts[len(rtts) // 2],
    )


def write_jsonl(path, rows):
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-10 live double run")
    ap.add_argument("--mode", default="bank", choices=sorted(MODES))
    ap.add_argument("--out", default=os.path.join(HERE, "..", "实操测试数据",
                                                  "S2-10-live.jsonl"))
    ap.add_argument("--dry", default=DRY, help="dry-run jsonl (the model)")
    ap.add_argument("--heartbeat-every", type=int, default=0,
                    help="send one black-box heartbeat every N solutions")
    ap.add_argument("--tasks", default="",
                    help="comma separated task ids (bank mode)")
    ap.add_argument("--case", type=int, default=0, help="case index (drop)")
    ap.add_argument("--boot-wait", type=float, default=15.0)
    ap.add_argument("--mismatch-count", type=int, default=10)
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    args.tasks = [int(t) for t in args.tasks.split(",") if t.strip()]

    dry = load_dryrun(args.dry)
    outdir = os.path.dirname(os.path.abspath(args.out))
    if outdir and not os.path.isdir(outdir):
        os.makedirs(outdir)
    # Bank/mismatch rows are appended as they finish: a stall in the middle of
    # 282 rows must not throw away the 200 that already happened.
    sink = None
    if args.mode in ("bank", "mismatch"):
        sink = open(args.out, "w", encoding="utf-8")
    link = Link(COORD)
    runner = Runner(link, dry, verbose=not args.quiet, sink=sink)
    summary = {}
    try:
        link.drain(0.5)
        if not runner.select_target("X"):
            raise SystemExit("coordinator did not answer MTT|X")
        result = MODES[args.mode](runner, args)
        if args.mode == "bank":
            summary = summarize(runner.rows)
            summary.update(result)
            write_jsonl(args.out, runner.rows)
            if runner.hb:
                write_jsonl(args.out.replace(".jsonl", "-heartbeat.jsonl"),
                            runner.hb)
                summary["heartbeats"] = dict(
                    sent=len(runner.hb),
                    acked=sum(1 for h in runner.hb if h["acked"]))
        elif args.mode == "mismatch":
            summary = dict(result)
            write_jsonl(args.out, runner.rows)
        else:
            summary = dict(result)
            if runner.rows:
                write_jsonl(args.out, runner.rows)
        summary["mode"] = args.mode
        summary["out"] = os.path.abspath(args.out)
    finally:
        link.close()
        if sink is not None:
            sink.close()
    print(json.dumps(summary, ensure_ascii=False, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


