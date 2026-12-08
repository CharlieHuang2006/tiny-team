"""s205_faults -- the S2-05 failure tests, one subcommand each.

Every subcommand writes its own evidence file under 实操测试数据/; nothing is
claimed that is not in one of them.

    python3 s205_faults.py upload      # ASU -> ASUOK, then ASV reads the card back
    python3 s205_faults.py sync        # ASY -> ASYOK, both ASL lines
    python3 s205_faults.py spoof       # ASS from the Mac: E_SPOOF, index unchanged
    python3 s205_faults.py corrupt     # one byte flipped in the relayed sync
    python3 s205_faults.py mismatch    # ASJ: 10 forced disagreements
    python3 s205_faults.py powercut    # reset A and B mid-request, 3 each
    python3 s205_faults.py leak        # structure + plaintext search
    python3 s205_faults.py cost        # latency by output size
"""
import argparse
import glob
import hashlib
import json
import os
import re
import statistics
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import judge_model as J          # noqa: E402
import judge_serial as S         # noqa: E402
from bank import tasks as bank   # noqa: E402

DATA = os.path.join(HERE, "..", "实操测试数据")
BANK_DIR = os.path.join(DATA, "S2-04-bank")


def lib_bytes():
    return open(os.path.join(BANK_DIR, "ans.bin"), "rb").read()


def run_solution(task_id, solution, data):
    path = os.path.join(BANK_DIR, "_case.txt")
    with open(path, "wb") as f:
        f.write(data)
    cp = subprocess.run(
        [sys.executable, os.path.join(HERE, "bank", "run_solution.py"),
         "--task", str(task_id), "--solution", solution, "--input", path],
        capture_output=True, timeout=5.0)
    if cp.returncode != 0:
        raise RuntimeError(cp.stderr.decode()[:200])
    return cp.stdout


def known_pass():
    """(task, case, bytes) that the bank says PASS."""
    tid = 1
    data = bank.CASES[tid]["cases"][0].encode("utf-8")
    return tid, 0, run_solution(tid, "ref", data)


class Evidence:
    def __init__(self, name):
        self.path = os.path.join(DATA, name)
        self.lines = []

    def add(self, text=""):
        self.lines.append(text)
        print(text)

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.lines) + "\n")
        return self.path


def cmd_upload(args):
    ev = Evidence("S2-05-upload.txt")
    lib = lib_bytes()
    ev.add("# S2-05 upload: ASU + AS2 -> B's card, then ASV reads it back")
    ev.add("library bytes = %d, entries = %d, sha256 = %s"
           % (len(lib), J.lib_count(lib), hashlib.sha256(lib).hexdigest()))
    ok = rb_ok = False
    with S.Link(args.port) as link:
        link.drain(0.4)
        t0 = time.time()
        sha, frames, reply, extras = S.upload(link, lib, bank=1)
        dt = time.time() - t0
        ev.add("sent %d frames in %.2f s (%.1f frames/s)"
               % (frames, dt, frames / max(dt, 0.001)))
        ev.add("reply: %s" % reply)
        ok = reply is not None and reply.startswith(
            "ASUOK|1|%d|%s" % (J.lib_count(lib), sha))
        ev.add("ASUOK matches the Mac digest: %s" % ok)
        rb, rb_extra = S.readback(link)
        ev.add("read-back from the card: %s" % rb)
        rb_ok = rb is not None and rb == "ASV|B|%d|%d|%s" % (
            J.lib_count(lib), len(lib), sha)
        ev.add("read-back matches what was uploaded: %s" % rb_ok)
        ev.add("status after upload: %s" % S.status(link))
        for line in extras + rb_extra:
            ev.add("extra: %s" % line)
    ev.add("RESULT: %s" % ("PASS" if ok and rb_ok else "FAIL"))
    ev.save()
    return 0 if ok and rb_ok else 1


def cmd_sync(args):
    ev = Evidence("S2-05-sync.txt")
    lib = lib_bytes()
    sha = hashlib.sha256(lib).hexdigest()
    ev.add("# S2-05 index sync: B's card -> coordinator -> A's PSRAM")
    ok = False
    both = []
    with S.Link(args.port) as link:
        link.drain(0.4)
        ev.add("status before: %s" % S.status(link))
        t0 = time.time()
        reply, extras = S.sync(link, bank=1)
        dt = time.time() - t0
        ev.add("reply after %.2f s: %s" % (dt, reply))
        ok = reply is not None and reply.startswith(
            "ASYOK|1|%d|%s" % (J.lib_count(lib), sha))
        st = S.status(link)
        ev.add("status after: %s" % st)
        both = [l for l in st if l.startswith("ASL|") and l.split("|")[2] == "1"
                and l.split("|")[4] == sha]
        ev.add("both boards ready with the same digest: %s" % (len(both) == 2))
        for line in extras:
            ev.add("extra: %s" % line)
    ev.add("RESULT: %s" % ("PASS" if ok and len(both) == 2 else "FAIL"))
    ev.save()
    return 0 if ok and len(both) == 2 else 1


def cmd_spoof(args):
    ev = Evidence("S2-05-spoof.txt")
    real = lib_bytes()
    fake = bytearray(real)
    # An entry the real bank does not contain: task 99, case 0.  The format is
    # valid on purpose -- what is tested is the origin check, not parsing.
    fake += (99).to_bytes(4, "little") + (0).to_bytes(4, "little") + bytes([0]) \
        + bytes(3) + hashlib.sha256(b"fake\n").digest() + bytes(4)
    fake[8:12] = (J.lib_count(real) + 1).to_bytes(4, "little")
    fake = bytes(fake)
    ev.add("# S2-05 spoof: the Mac tries to be B and feed A a fake index")
    ev.add("real digest %s" % hashlib.sha256(real).hexdigest())
    ev.add("fake digest %s (one extra entry: task 99 case 0)"
           % hashlib.sha256(fake).hexdigest())
    spoofs, unchanged, unknown = [], False, False
    with S.Link(args.port) as link:
        link.drain(0.4)
        before = S.status(link)
        ev.add("status before: %s" % before)
        got = S.spoof_index(link, fake, bank=1, rounds=3)
        for line in got:
            ev.add("heard: %s" % line)
        spoofs = [l for l in got if l.startswith("E_SPOOF")]
        ev.add("E_SPOOF lines: %d (want 3)" % len(spoofs))
        after = S.status(link)
        ev.add("status after: %s" % after)
        a_before = [l for l in before if l.startswith("ASL|A")]
        a_after = [l for l in after if l.startswith("ASL|A")]
        unchanged = bool(a_after) and a_before == a_after
        ev.add("A's status unchanged: %s" % unchanged)
        rep = S.judge_once(link, 9001, 99, 0, b"fake\n")
        ev.add("judge task 99 (exists only in the fake bank): %s" % rep)
        unknown = rep is not None and rep["t"] == "ASR" and \
            rep["verdict"] == "UNKNOWN"
        ev.add("verdict UNKNOWN, i.e. the fake index was not adopted: %s"
               % unknown)
    ok = len(spoofs) == 3 and unchanged and unknown
    ev.add("RESULT: %s" % ("PASS" if ok else "FAIL"))
    ev.save()
    return 0 if ok else 1


def cmd_corrupt(args):
    ev = Evidence("S2-05-corrupt-sync.txt")
    lib = lib_bytes()
    ev.add("# S2-05 corrupted sync: one base64 character flipped on the way to A")
    ev.add("real digest %s" % hashlib.sha256(lib).hexdigest())
    lines, saw = S.reset_and_capture(S.PORTS["A"])
    ev.add("A reset: saw_rst=%s" % saw)
    for l in lines[:6]:
        ev.add("  boot: %s" % l)
    a_unready = not_pass = recovered = False
    with S.Link(args.port) as link:
        link.drain(0.4)
        st = []
        for _ in range(25):
            st = S.status(link, timeout=2.0)
            if any(l.startswith("ASL|A") for l in st):
                break
            time.sleep(1)
        ev.add("status after reset: %s" % st)
        a = [l for l in st if l.startswith("ASL|A")]
        a_unready = bool(a) and a[0].split("|")[2] == "0"
        ev.add("A is not ready before the sync: %s" % a_unready)

        S.arm_corrupt(link)
        time.sleep(0.2)
        rep, extras = S.sync(link, 1, timeout=20)
        ev.add("sync reply with one byte corrupted: %s" % rep)
        for l in extras:
            ev.add("  extra: %s" % l)
        st = S.status(link)
        ev.add("status after the corrupted sync: %s" % st)
        a = [l for l in st if l.startswith("ASL|A")]
        still_out = bool(a) and a[0].split("|")[2] == "0"
        ev.add("A stayed not-ready: %s" % still_out)

        tid, ci, sub = known_pass()
        rep2 = S.judge_once(link, 9100, tid, ci, sub)
        ev.add("judge while A has no index: %s" % rep2)
        not_pass = rep2 is not None and not (
            rep2["t"] == "ASR" and rep2["verdict"] == "PASS")
        ev.add("not a PASS: %s" % not_pass)
        if rep2 is not None and rep2["t"] == "ASM":
            ev.add("  ASM fields A=%s B=%s (A's ERROR is visible, not hidden)"
                   % (rep2["a"], rep2["b"]))

        rep3, _ = S.sync(link, 1, timeout=20)
        ev.add("clean re-sync: %s" % rep3)
        rep4 = S.judge_once(link, 9101, tid, ci, sub)
        ev.add("judge after recovery: %s" % rep4)
        recovered = rep4 is not None and rep4["t"] == "ASR" and \
            rep4["verdict"] == "PASS"
    ok = saw and a_unready and still_out and not_pass and recovered
    ev.add("RESULT: %s" % ("PASS" if ok else "FAIL"))
    ev.save()
    return 0 if ok else 1


def cmd_mismatch(args):
    ev = Evidence("S2-05-mismatch.txt")
    ev.add("# S2-05 JUDGE_MISMATCH: A's verdict forced wrong, 15 times")
    ev.add("#   force FAIL / UNKNOWN on a correct answer, PASS on a wrong one")
    tid, ci, sub = known_pass()
    sub2 = run_solution(1, "wrong0", bank.CASES[1]["cases"][0].encode("utf-8"))
    plan = ([("FAIL", sub), ("UNKNOWN", sub), ("PASS", sub2)] * 5)
    asm = pass_seen = 0
    clean = False
    with S.Link(args.port) as link:
        link.drain(0.4)
        for i, (verdict, data) in enumerate(plan):
            S.arm_bad_verdict(link, "A", 1, verdict)
            time.sleep(0.12)
            rep = S.judge_once(link, 9200 + i, tid, ci, data)
            label = rep["t"] if rep else "LOST"
            ev.add("%2d force %-7s -> %-4s %s" % (i + 1, verdict, label, rep))
            if rep is not None and rep["t"] == "ASM":
                asm += 1
            if rep is not None and rep["t"] == "ASR" and \
                    rep["verdict"] == "PASS":
                pass_seen += 1
        rep = S.judge_once(link, 9299, tid, ci, sub)
        ev.add("after the injections: %s" % rep)
        clean = rep is not None and rep["t"] == "ASR" and rep["verdict"] == "PASS"
    ok = asm == len(plan) and pass_seen == 0 and clean
    ev.add("ASM reported: %d/%d; PASS while injected: %d; clean afterwards: %s"
           % (asm, len(plan), pass_seen, clean))
    ev.add("RESULT: %s" % ("PASS" if ok else "FAIL"))
    ev.save()
    return 0 if ok else 1


def _cut_once(ev, link, who, req, tid, ci, sub):
    port = S.PORTS[who]
    frames = J.frames_for_submission(req, tid, ci, sub)
    link.send(frames[0])           # header only: the judges are mid-request
    time.sleep(0.35)
    lines, saw = S.reset_and_capture(port, seconds=12)
    rst = [l for l in lines if "rst:0x" in l or "POWERON" in l]
    for l in rst[:2]:
        ev.add("  %s boot: %s" % (who, l))
    # The survivor now receives the rest and finishes the submission; the
    # rebooted judge has no session, so it cannot answer.  The coordinator is
    # left holding one verdict and must turn that into an ERROR -- never into
    # the survivor's PASS.
    for fr in frames[1:]:
        link.send(fr)
        time.sleep(S.FRAME_GAP)
    got = []
    deadline = time.time() + 8.0
    while time.time() < deadline:
        line = link.readline(0.3)
        if line and line.startswith(("ASR|", "ASM|")):
            parts = line.split("|")
            if len(parts) > 1 and parts[1] == str(req):
                got.append(line)
                break
    link.drain(0.8)
    return saw, rst, got


def cmd_powercut(args):
    ev = Evidence("S2-05-powercut.txt")
    ev.add("# S2-05 power cut: A and B really reset mid-request, 3 times each")
    tid, ci, sub = known_pass()
    runs = ok_runs = 0
    req = 9300
    with S.Link(args.port) as link:
        link.drain(0.4)
        for who in ("A", "B"):
            for i in range(3):
                runs += 1
                ev.add("run %d: reset %s, req %d" % (runs, who, req))
                saw, rst, got = _cut_once(ev, link, who, req, tid, ci, sub)
                ev.add("  saw_rst=%s, replies for req: %s" % (saw, got))
                not_pass = bool(got) and all(
                    not (g.startswith("ASR|") and g.split("|")[4] == "PASS")
                    for g in got)
                ev.add("  never a PASS: %s" % not_pass)
                if who == "A":
                    rep, _ = S.sync(link, 1, timeout=25)
                    ev.add("  re-sync A: %s" % rep)
                else:
                    for _ in range(12):
                        st = S.status(link)
                        b = [l for l in st if l.startswith("ASL|B")]
                        if b and b[0].split("|")[2] == "1":
                            ev.add("  B reloaded its own index: %s" % b[0])
                            break
                        time.sleep(1)
                req += 1
                rep = S.judge_once(link, req, tid, ci, sub)
                ev.add("  judge after recovery: %s" % rep)
                rec = rep is not None and rep["t"] == "ASR" and \
                    rep["verdict"] == "PASS"
                ev.add("  recovered: %s" % rec)
                if saw and not_pass and rec:
                    ok_runs += 1
                req += 1
    ev.add("runs with rst evidence, no silent PASS, and recovery: %d/%d"
           % (ok_runs, runs))
    ev.add("RESULT: %s" % ("PASS" if ok_runs == runs == 6 else "FAIL"))
    ev.save()
    return 0 if ok_runs == runs == 6 else 1


def _evidence_text():
    text = []
    for p in sorted(glob.glob(os.path.join(DATA, "S2-05-*"))):
        if os.path.isdir(p) or p.endswith(".json"):
            continue
        try:
            text.append(open(p, encoding="utf-8", errors="replace").read())
        except OSError:
            pass
    return "\n".join(text)


def cmd_leak(args):
    ev = Evidence("S2-05-leak-check.txt")
    text = _evidence_text()
    # Replies appear in three shapes in the evidence: raw lines, a `reply`
    # field in the bank jsonl, and want=/got= lines in the vector file.  One
    # regex finds the frame wherever it sits.
    cands = re.findall(r"AS[RM]\|[0-9][0-9a-zA-Z|]*", text)
    ev.add("# S2-05 leak check")
    ev.add("evidence scanned: %d characters; reply frames found: %d"
           % (len(text), len(cands)))
    bad_shape = bad_token = 0
    for c in cands:
        parts = c.split("|")
        if c.startswith("ASR|"):
            good = (len(parts) == 7 and parts[4] in
                    ("PASS", "FAIL", "UNKNOWN", "ERROR") and
                    len(parts[5]) == 64 and parts[6] in ("A", "B"))
        else:
            good = (len(parts) == 7 and len(parts[6]) == 64)
        if not good:
            bad_shape += 1
        low = c.lower()
        if any(t in low for t in ("expected", "answer", "truth")):
            bad_token += 1
    ev.add("frames with a field count / verdict outside the whitelist: %d"
           % bad_shape)
    ev.add("frames containing expected/answer/truth: %d" % bad_token)

    rows = json.load(open(os.path.join(BANK_DIR, "cases.json"), encoding="utf-8"))
    checked = hits = 0
    shortest = None
    for r in rows:
        exp = bytes.fromhex(r["expected_hex"])
        shortest = len(exp) if shortest is None else min(shortest, len(exp))
        if len(exp) < 8:
            continue
        try:
            s = exp.decode("ascii")
        except UnicodeDecodeError:
            continue
        if not s.isprintable():
            continue
        checked += 1
        if s in text:
            hits += 1
            ev.add("HIT: %r" % s)
    ev.add("shortest expected output in the bank: %s B" % shortest)
    ev.add("expected outputs >= 8 printable ASCII bytes searched: %d" % checked)
    ev.add("hits in any S2-05 evidence file: %d" % hits)
    if checked == 0:
        ev.add("note: every bank answer is shorter than 8 B, so the plaintext "
               "search has no probe long enough to be meaningful; the "
               "structural check above is the primary test (S2-04 said the same).")
    ok = bad_shape == 0 and bad_token == 0 and hits == 0 and len(cands) >= 150
    ev.add("RESULT: %s" % ("PASS" if ok else "FAIL"))
    ev.save()
    return 0 if ok else 1


def cmd_cost(args):
    ev = Evidence("S2-05-cost.txt")
    ev.add("# S2-05 cost: one judgement round trip, by submission size")
    samples = []
    with S.Link(args.port) as link:
        link.drain(0.4)
        t0 = time.time()
        rep, _ = S.sync(link, 1, timeout=25)
        ev.add("sync (B's card -> A's PSRAM): %.2f s, reply %s"
               % (time.time() - t0, rep))
        req = 9500
        done = False
        for tid in sorted(bank.CASES):
            for ci, data in enumerate(bank.CASES[tid]["cases"]):
                for sol in ("ref", "wrong0", "wrong1"):
                    sub = run_solution(tid, sol, data.encode("utf-8"))
                    t0 = time.perf_counter()
                    r = S.judge_once(link, req, tid, ci, sub)
                    dt = (time.perf_counter() - t0) * 1000.0
                    samples.append((len(sub), dt, r["verdict"] if r else "LOST"))
                    req += 1
                    if len(samples) >= 90:
                        done = True
                        break
                if done:
                    break
            if done:
                break

    def stat(name, xs):
        if not xs:
            return
        xs = sorted(xs)
        p95 = xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]
        ev.add("%-14s n=%-3d median %6.1f ms  p95 %6.1f ms  max %6.1f ms"
               % (name, len(xs), statistics.median(xs), p95, xs[-1]))

    stat("all", [s[1] for s in samples])
    for lo, hi, name in ((0, 31, "<32 B"), (32, 127, "32-127 B"),
                         (128, 511, "128-511 B"), (512, 10 ** 9, ">=512 B")):
        stat(name, [s[1] for s in samples if lo <= s[0] <= hi])
    lost = [s for s in samples if s[2] == "LOST"]
    ev.add("lost replies: %d / %d" % (len(lost), len(samples)))
    ev.add("RESULT: %s" % ("PASS" if not lost else "FAIL"))
    ev.save()
    return 0 if not lost else 1


def _bbs(link):
    extras = []
    link.send("BBQ|0|0")
    line = link.wait_for("BBS|", timeout=8.0, extras=extras)
    if line is None:
        return None
    return int(line.split("|")[1])


def _reassemble(path):
    """BBD|seq|i|n|b64 -> {seq: payload bytes}."""
    import base64
    import collections
    parts = collections.defaultdict(dict)
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line.startswith("BBD|"):
            continue
        f = line.split("|")
        if len(f) != 5:
            continue
        seq, i, n = int(f[1]), int(f[2]), int(f[3])
        parts[seq][i] = base64.b64decode(f[4])
    return {s: b"".join(v[k] for k in sorted(v)) for s, v in parts.items()}


def cmd_blackbox(args):
    ev = Evidence("S2-05-blackbox.txt")
    ev.add("# S2-05 black box: one record per judgement on B, content = the reply")
    tid, ci, sub = known_pass()
    sub2 = run_solution(1, "wrong0", bank.CASES[1]["cases"][0].encode("utf-8"))
    replies = []
    bbs0 = bbs1 = None
    with S.Link(args.port) as link:
        link.drain(0.4)
        # A complete request first, so no half-open session is carried in.
        S.judge_once(link, 9400, tid, ci, sub)
        bbs0 = _bbs(link)
        ev.add("chain seq before: %s" % bbs0)
        for i in range(20):
            data = sub if i % 2 == 0 else sub2
            r = S.judge_once(link, 9410 + i, tid, ci, data)
            text = ""
            if r is not None:
                text = ("ASR|%d|%d|%d|%s|%s|%s" %
                        (r["req"], r["task"], r["case"], r["verdict"],
                         r["got_sha"].hex(), r["judge"]))
            replies.append(text)
            ev.add("  %2d %s" % (i + 1, text))
        bbs1 = _bbs(link)
        ev.add("chain seq after: %s (delta %s)"
               % (bbs1, (bbs1 - bbs0) if None not in (bbs0, bbs1) else "?"))

    dump = os.path.join(DATA, "S2-05-blackbox.dump")
    code = os.path.join(HERE, "..", "..", "2-黑盒记录", "code")
    n = (bbs1 - bbs0) if None not in (bbs0, bbs1) else 20
    cp = None
    for attempt in range(3):
        cmd = [sys.executable, os.path.join(code, "bb_dump.py"),
               "--port", args.port, "--from", str(bbs0), "--n", str(n),
               "--out", dump]
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        ev.add("bb_dump attempt %d: rc=%d %s"
               % (attempt + 1, cp.returncode, cp.stdout.strip()[-200:]))
        if cp.returncode == 0:
            break
    records = _reassemble(dump)
    payloads = []
    bad = 0
    for s in sorted(records):
        rec = records[s]
        if len(rec) < 140 or rec[:4] != b"BBR1":
            bad += 1
            continue
        plen = int.from_bytes(rec[36:40], "little")
        if rec[6] != 2:          # BB_SRC_MINIREPLY
            bad += 1
            continue
        payloads.append(rec[140:140 + plen])
    asr = [p for p in payloads
           if p.startswith(b"ASR|") or p.startswith(b"ASM|")]
    ev.add("records in window: %d (bad/no-reply %d); of them replies: %d (want %d)"
           % (len(records), bad, len(asr), len(replies)))
    same = ([p.decode("ascii").rstrip("\n") for p in asr] ==
            [r[:-2] + "|B" if r.endswith("|A") else r for r in replies])
    ev.add("payloads equal B's own replies (Mac's line with judge B): %s" % same)

    # The window starts mid-chain, so verify it the way bb_verify documents:
    # prev0=None means "adopt the first record's prev_hash instead of demanding
    # zeros", which is exactly what a slice dumped from seq N looks like.
    sys.path.insert(0, code)
    import bb_verify as V          # noqa: E402
    buf = b"".join(records[s] for s in sorted(records))
    res = V.verify(buf, prev0=None, seq0=bbs0)
    ev.add("bb_verify (mid-chain slice): verdict=%s first_break=%s"
           % (res.get("verdict"), res.get("first_break")))
    ok = (len(asr) == len(replies) == n and same and
          res.get("first_break") is None)
    ev.add("RESULT: %s" % ("PASS" if ok else "FAIL"))
    ev.save()
    return 0 if ok else 1


CMDS = dict(upload=cmd_upload, sync=cmd_sync, spoof=cmd_spoof,
            corrupt=cmd_corrupt, mismatch=cmd_mismatch, powercut=cmd_powercut,
            blackbox=cmd_blackbox, leak=cmd_leak, cost=cmd_cost)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=sorted(CMDS))
    ap.add_argument("--port", default=S.PORTS["coord"])
    args = ap.parse_args(argv)
    return CMDS[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())




