"""s207_faults -- the S2-07 failure cases, run on the real boards.

    python3 s207_faults.py mismatch   -> ../实操测试数据/S2-07-mismatch.txt
    python3 s207_faults.py powercut   -> ../实操测试数据/S2-07-powercut.txt
    python3 s207_faults.py dedup      -> ../实操测试数据/S2-07-dedup.txt
    python3 s207_faults.py spoof      -> ../实操测试数据/S2-07-spoof.txt

Each command does one thing, then reads the chain back (S2-06 tools) and writes
what the card says -- not what the plan expected.  Every number in the evidence
file comes from a record read off the card or from a receipt the board sent.
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import judge_final_model as JF   # noqa: E402
import judge_model as J          # noqa: E402
import judge_serial as S         # noqa: E402
import s207_lib as L             # noqa: E402
from bank import tasks as bank   # noqa: E402
from s207_chain import run_solution, status_seq  # noqa: E402

OUT = os.path.join(HERE, "..", "实操测试数据")


class Ev:
    """One evidence file, one list of lines."""

    def __init__(self, name):
        self.path = os.path.join(OUT, name)
        self.lines = []

    def add(self, text=""):
        self.lines.append(text)
        print(text)

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n")
        return self.path


def submission(task_id=1, case=0, sol="ref"):
    """A submission the bank calls PASS -- the control case for the faults."""
    data = bank.CASES[task_id]["cases"][case].encode("utf-8")
    sub = run_solution(task_id, sol, data,
                       os.path.join(HERE, "..", "实操测试数据", "S2-04-bank"))
    return task_id, case, sub


def read_chain(port, frm, n):
    chain = L.Chain(port)
    try:
        res = chain.fetch(frm, n)
    finally:
        chain.close()
    recs, ver, tail = L.records_of(res, frm)
    return recs, ver, tail, res


def jf_of(recs):
    """req -> (seq, parsed JUDGEFINAL record) -- one entry per judgement."""
    out = {}
    for seq, (raw, rec) in L.jf_records(recs).items():
        out[rec["req"]] = (seq, rec)
    return out


def label(req, reply, receipt, t_rep, t_rec):
    return dict(req=req,
                verdict=(reply["verdict"] if reply and reply["t"] == "ASR"
                         else (J.VERDICT_MISMATCH if reply else "LOST")),
                verdict_a=(reply.get("a", reply.get("judge", "")) if reply else ""),
                verdict_b=(reply.get("b", "") if reply else ""),
                bb_seq=(receipt["seq"] if receipt else None),
                unlogged=(receipt is None or receipt["seq"] is None),
                t_reply_ms=None if t_rep is None else round(t_rep * 1000),
                t_receipt_ms=None if t_rec is None else round(t_rec * 1000))


def reply_text(reply):
    if reply is None:
        return "-"
    if reply["t"] == "ASR":
        return "ASR|%d|%d|%d|%s|%s|%s" % (
            reply["req"], reply["task"], reply["case"], reply["verdict"],
            reply["got_sha"].hex(), reply["judge"])
    return "ASM|%d|%d|%d|%s|%s|%s" % (
        reply["req"], reply["task"], reply["case"], reply["a"], reply["b"],
        reply["got_sha"].hex())


def judge_with_reset(link, req, tid, ci, sub, who, seconds=6.5):
    """Send the submission, then reset one judge before it can answer.

    The frame is on the wire first: that is what makes this "the judge died
    holding a request" instead of "the judge was never asked".  The coordinator
    waits its 2 s pairing timeout, so a missing judge becomes an ERROR instead
    of an answer from the one that is left.
    """
    frames = J.frames_for_submission(req, tid, ci, sub)
    link.drain(0.02)
    t0 = time.time()
    link.send_frames(frames)
    lines, saw_rst = S.reset_and_capture(S.PORTS[who], seconds=seconds)
    extras = []
    line = link.wait_for(("ASR|", "ASM|"), timeout=10.0, req=req, extras=extras)
    t_reply = time.time() - t0
    reply = S.parse_reply(line) if line else None
    receipt = S._receipt_in(extras, req)
    t_rec = None
    if receipt is None:
        deadline = time.time() + 5.0
        while time.time() < deadline:
            got = link.readline(0.2)
            if got is None:
                continue
            if got.startswith("ASFR|"):
                try:
                    rec = JF.parse_receipt(got + "\n")
                except JF.FrameError:
                    extras.append(got)
                    continue
                if rec["req"] == req:
                    receipt = rec
                    t_rec = time.time() - t0
                    break
            extras.append(got)
    return reply, receipt, t_reply, t_rec, saw_rst, lines


def cmd_powercut(args):
    ev = Ev("S2-07-powercut.txt")
    ev.add("# S2-07 掉板：A 被 RTS 按在复位里 ×3（请求发出时 A 不在总线上）→ 链上")
    ev.add("#           final=ERROR、verdict_A='-'；B 复位 ×3 → 标签 unlogged、0 假记录；")
    ev.add("#           B 恢复后照常进链。释放复位后的 rst:0x1 行是复位证据。")
    tid, ci, sub = submission()
    req = args.req0
    rows_a, rows_b, after = [], [], []
    with S.Link(args.port) as link:
        link.drain(0.5)
        seq0 = status_seq(link)
        ev.add("chain next seq before: %s" % seq0)

        for i in range(3):
            reply, receipt, tr, tc, saw, lines = judge_with_held_reset(
                link, req, tid, ci, sub, "A")
            row = label(req, reply, receipt, tr, tc)
            row["reply"] = reply_text(reply)
            row["saw_rst"] = bool(saw)
            row["rst_line"] = next((l for l in lines if "rst:0x" in l), "")
            rows_a.append(row)
            ev.add("A run %d req %-5d saw_rst=%-5s reply=%-58s bb_seq %s"
                   % (i + 1, req, saw, row["reply"], row["bb_seq"]))
            if row["rst_line"]:
                ev.add("      %s" % row["rst_line"][:110])
            req += 1

        line, _x = S.sync(link, 1, timeout=40)
        ev.add("A index resynced after the resets -> %s" % line)

        for i in range(3):
            reply, receipt, tr, tc, saw, lines = judge_with_reset(
                link, req, tid, ci, sub, "B", seconds=8.0)
            row = label(req, reply, receipt, tr, tc)
            row["reply"] = reply_text(reply)
            row["saw_rst"] = bool(saw)
            row["rst_line"] = next((l for l in lines if "rst:0x" in l), "")
            rows_b.append(row)
            ev.add("B run %d req %-5d saw_rst=%-5s reply=%-58s bb_seq %s "
                   "unlogged=%s" % (i + 1, req, saw, row["reply"],
                                    row["bb_seq"], row["unlogged"]))
            if row["rst_line"]:
                ev.add("      %s" % row["rst_line"][:110])
            req += 1

        ready = False
        deadline = time.time() + 120
        while time.time() < deadline:
            for l in S.status(link, timeout=2.0):
                if l.startswith("ASL|B|1|"):
                    ready = True
                    ev.add("B ready again: %s" % l)
            if ready:
                break
            time.sleep(3)
        if not ready:
            ev.add("B did NOT come back within 120 s")

        reply, receipt, tr, tc, _x = S.judge_once_bb(link, req, tid, ci, sub)
        row = label(req, reply, receipt, tr, tc)
        row["reply"] = reply_text(reply)
        after.append(row)
        ev.add("after recovery req %-5d reply=%-58s bb_seq %s"
               % (req, row["reply"], row["bb_seq"]))
        req += 1
        seq1 = status_seq(link)
        ev.add("chain next seq after: %s" % seq1)

    recs, ver, tail, res = read_chain(args.port, seq0, seq1 - seq0)
    jf = jf_of(recs)
    ev.add("")
    ev.add("read back: %d records in [%d,%d), %d missing, chain_ok=%s"
           % (len(recs), seq0, seq1, len(res["missing"]), ver["ok"]))
    ok_a = 0
    for row in rows_a:
        entry = jf.get(row["req"])
        if entry is None:
            ev.add("A req %d: NO record" % row["req"])
            continue
        seq, rec = entry
        good = (rec["final"] == "ERROR" and rec["va"] == "-" and
                seq == row["bb_seq"])
        ok_a += 1 if good else 0
        ev.add("A req %-5d card seq %-5d final=%-6s va=%-3s vb=%-6s %s"
               % (row["req"], seq, rec["final"], rec["va"], rec["vb"],
                  "OK" if good else "NOT WHAT THE RULE SAYS"))
    ok_b = 0
    for row in rows_b:
        has = row["req"] in jf
        good = (row["unlogged"] and not has)
        ok_b += 1 if good else 0
        ev.add("B req %-5d unlogged=%-5s card_has_record=%-5s %s"
               % (row["req"], row["unlogged"], has,
                  "OK" if good else "A RECORD THAT SHOULD NOT EXIST"))
    ok_c = 0
    for row in after:
        entry = jf.get(row["req"])
        if entry is None:
            ev.add("recovered req %d: NO record" % row["req"])
            continue
        seq, rec = entry
        good = (seq == row["bb_seq"] and rec["final"] == row["verdict"])
        ok_c += 1 if good else 0
        ev.add("recovered req %-5d card seq %-5d final=%-6s %s"
               % (row["req"], seq, rec["final"], "OK" if good else "MISMATCH"))
    ev.add("")
    ev.add("A 3/3 final=ERROR with verdict_A='-': %d/3" % ok_a)
    ev.add("B 3/3 unlogged with no record: %d/3" % ok_b)
    ev.add("judging logged again after B came back: %d/1" % ok_c)
    ev.add("rows: %s" % json.dumps(dict(a=rows_a, b=rows_b, after=after),
                                   sort_keys=True))
    ev.save()
    return 0 if (ok_a == 3 and ok_b == 3 and ok_c == 1 and
                 len(res["missing"]) == 0) else 1


def judge_with_held_reset(link, req, tid, ci, sub, who, hold=0.3,
                          boot_seconds=6.0):
    """Hold one judge in reset, ask, then let it boot.

    The first S2-07 attempt sent the frames first and pulsed reset afterwards;
    on a judge that answers in ~150 ms the pulse arrived *after* the verdict
    (1 of 3 came back PASS with both judges present).  So the reset is held
    across the request instead: the request is on the wire while that judge is
    provably not on the bus, which is the state the test claims to measure.
    The ``rst:`` line after release is the evidence that it really was reset.
    """
    import serial

    frames = J.frames_for_submission(req, tid, ci, sub)
    s = serial.Serial(S.PORTS[who], 115200, timeout=0.2)
    extras = []
    lines = []
    try:
        s.setDTR(False)
        s.setRTS(True)                      # EN low: the chip is held in reset
        time.sleep(hold)
        t0 = time.time()
        link.send_frames(frames)
        line = link.wait_for(("ASR|", "ASM|"), timeout=9.0, req=req,
                             extras=extras)
        t_reply = time.time() - t0
        reply = S.parse_reply(line) if line else None
        receipt = S._receipt_in(extras, req)
        t_rec = None
        if receipt is None:
            deadline = time.time() + 6.0
            while time.time() < deadline:
                got = link.readline(0.2)
                if got is None:
                    continue
                if got.startswith("ASFR|"):
                    try:
                        rec = JF.parse_receipt(got + "\n")
                    except JF.FrameError:
                        extras.append(got)
                        continue
                    if rec["req"] == req:
                        receipt = rec
                        t_rec = time.time() - t0
                        break
                extras.append(got)
        s.setRTS(False)
        deadline = time.time() + boot_seconds
        while time.time() < deadline:
            raw = s.readline()
            if not raw:
                continue
            text = raw.decode("ascii", "replace").rstrip("\r\n")
            if text:
                lines.append(text)
    finally:
        s.close()
    saw = any("rst:0x" in l or "POWERON" in l for l in lines)
    return reply, receipt, t_reply, t_rec, saw, lines


def cmd_mismatch(args):
    ev = Ev("S2-07-mismatch.txt")
    ev.add("# S2-07: JUDGE_MISMATCH reaches the chain (ASJ forces A's next "
           "verdict to FAIL on a submission the bank calls PASS)")
    tid, ci, sub = submission()
    rows = []
    req = args.req0
    with S.Link(args.port) as link:
        link.drain(0.5)
        seq0 = status_seq(link)
        ev.add("chain next seq before: %s" % seq0)
        for i in range(args.n):
            S.arm_bad_verdict(link, "A", 1, "FAIL")
            time.sleep(0.15)
            reply, receipt, tr, tc, _x = S.judge_once_bb(link, req, tid, ci, sub)
            row = label(req, reply, receipt, tr, tc)
            row["reply"] = reply_text(reply)
            rows.append(row)
            ev.add("run %2d req %-5d reply %-60s bb_seq %s"
                   % (i + 1, req, row["reply"], row["bb_seq"]))
            req += 1
        seq1 = status_seq(link)
        ev.add("chain next seq after: %s" % seq1)

    recs, ver, tail, res = read_chain(args.port, seq0, seq1 - seq0)
    jf = jf_of(recs)
    ev.add("")
    ev.add("read back: %d records in [%d,%d), %d missing, chain_ok=%s"
           % (len(recs), seq0, seq1, len(res["missing"]), ver["ok"]))
    ok = 0
    for row in rows:
        entry = jf.get(row["req"])
        if entry is None:
            ev.add("req %d: NO JUDGEFINAL record" % row["req"])
            continue
        seq, rec = entry
        good = (rec["final"] == "JUDGE_MISMATCH" and rec["va"] == "FAIL" and
                rec["vb"] == "PASS" and seq == row["bb_seq"] and
                rec["got_sha"].hex() == row["reply"].split("|")[-1])
        ok += 1 if good else 0
        ev.add("req %-5d card seq %-5d final=%-14s va=%-5s vb=%-5s %s"
               % (row["req"], seq, rec["final"], rec["va"], rec["vb"],
                  "OK" if good else "MISMATCH"))
    ev.add("")
    ev.add("JUDGEFINAL records read: %d, all JUDGE_MISMATCH with va=FAIL vb=PASS: "
           "%d/%d" % (len(jf), ok, len(rows)))
    ev.add("rows: %s" % json.dumps(rows, sort_keys=True))
    ev.save()
    return 0 if ok == len(rows) and len(res["missing"]) == 0 else 1


def cmd_dedup(args):
    ev = Ev("S2-07-dedup.txt")
    ev.add("# S2-07 去重：同一个 req 连发 3 次，链上只允许 1 条最终判定")
    tid, ci, sub = submission()
    req = args.req0
    seqs = []
    with S.Link(args.port) as link:
        link.drain(0.5)
        seq0 = status_seq(link)
        ev.add("chain next seq before: %s" % seq0)
        for i in range(3):
            reply, receipt, tr, tc, _x = S.judge_once_bb(link, req, tid, ci, sub)
            seqs.append(receipt["seq"] if receipt else None)
            ev.add("send %d req %d -> reply %-58s bb_seq %s"
                   % (i + 1, req, reply_text(reply),
                      receipt["seq"] if receipt else None))
        seq1 = status_seq(link)
        ev.add("chain next seq after: %s" % seq1)

    recs, ver, tail, res = read_chain(args.port, seq0, seq1 - seq0)
    jf = jf_of(recs)
    n_jf = 1 if req in jf else 0
    n_mini = sum(1 for r in recs.values()
                 if r["src"] == L.M.SRC_MINIREPLY)
    ev.add("")
    ev.add("read back: %d records in [%d,%d), %d missing, chain_ok=%s"
           % (len(recs), seq0, seq1, len(res["missing"]), ver["ok"]))
    ev.add("JUDGEFINAL records for req %d: %d (must be 1)" % (req, n_jf))
    ev.add("MINIREPLY records in the window: %d (B answered 3 times; its own "
           "S2-05 records are kept unchanged)" % n_mini)
    ev.add("receipts: %s" % json.dumps(seqs))
    same = len(set(seqs)) == 1 and None not in seqs
    ev.add("all three receipts name the same record: %s" % same)
    ev.save()
    return 0 if (n_jf == 1 and same and len(res["missing"]) == 0) else 1


def cmd_spoof(args):
    ev = Ev("S2-07-spoof.txt")
    ev.add("# S2-07 防冒充：从 Mac 串口伪造最终判定帧 ≥3 次 → E_SPOOF，链上条数不变")
    req = args.req0
    got = []
    with S.Link(args.port) as link:
        link.drain(0.5)
        seq0 = status_seq(link)
        ev.add("chain next seq before: %s" % seq0)
        for i in range(3):
            forged = "ASF|%d|1|0|PASS|PASS|PASS|%s" % (req + i, "11" * 32)
            link.send(forged)
            line = link.wait_for("E_SPOOF|", timeout=3.0)
            got.append(line)
            ev.add("forged ASF  req %-5d -> %s" % (req + i, line))
            forged2 = "ASFR|%d|9999" % (req + i)
            link.send(forged2)
            line2 = link.wait_for("E_SPOOF|", timeout=3.0)
            got.append(line2)
            ev.add("forged ASFR req %-5d -> %s" % (req + i, line2))
        seq1 = status_seq(link)
        ev.add("chain next seq after: %s" % seq1)

    recs, ver, tail, res = read_chain(args.port, seq0, max(1, seq1 - seq0))
    jf = jf_of(recs)
    hits = sum(1 for l in got if l and l.startswith("E_SPOOF|"))
    forged_in_chain = [r for r in (req, req + 1, req + 2) if r in jf]
    ev.add("")
    ev.add("E_SPOOF lines: %d/6" % hits)
    ev.add("records added while spoofing: %d (must be 0)" % (seq1 - seq0))
    ev.add("forged reqs found in the chain: %s (must be [])"
           % json.dumps(forged_in_chain))
    ev.add("chain read back: %d records, %d missing, chain_ok=%s"
           % (len(recs), len(res["missing"]), ver["ok"]))
    ev.save()
    return 0 if (hits == 6 and seq1 == seq0 and not forged_in_chain) else 1


CMDS = {"mismatch": cmd_mismatch, "powercut": cmd_powercut,
        "dedup": cmd_dedup, "spoof": cmd_spoof}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=sorted(CMDS))
    ap.add_argument("--port", default=S.PORTS["coord"])
    ap.add_argument("--req0", type=int, default=0)
    ap.add_argument("--n", type=int, default=12,
                    help="mismatch: how many injected judgements")
    args = ap.parse_args(argv)
    if args.req0 == 0:
        args.req0 = 11000
    return CMDS[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
