"""s211_bank_guard -- S2-11 item 1: never judge against an unknown library.

S2-10's judge "regression" was not a firmware regression.  The 25-vector
replay (`s205_vectors.py`) uploads *that vector's own one-entry library* and
never puts the answer bank back; S2-10 then judged the reference solution 13 s
after the vectors finished, so `jl_lookup()` found (task 1, case 0) in a
one-entry library whose expected sha was the vector's own output.  FAIL was the
correct answer to the wrong question (`S2-10-vectors25.json` 15:55:12,
`S2-10-judge-chain3.txt` 15:55:25, card digest `2e73eaaf...` = vector 25).

The bank is mutable state on a shared card, so every run that judges has to
state which library it judges against and prove it:

    ensure_bank(link, lib)   ASL both units; upload + sync unless the digest is
                             already the wanted one; re-check; raise otherwise
    judge_smoke(link, lib)   ref -> PASS and wrong0 -> FAIL, on one row

A mismatch is an error, not a verdict: refusing to run is the only outcome
that cannot produce a false PASS or a false FAIL.
"""
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import judge_model as J          # noqa: E402
import judge_serial as S         # noqa: E402


class BankError(RuntimeError):
    """The boards do not hold the library this run means to judge against."""


def parse_asl(line):
    """ASL|unit|ready|count|digest  (the fourth field is *ready*, not bytes)."""
    f = (line or "").split("|")
    if len(f) < 5 or f[0] != "ASL":
        return None
    try:
        return dict(unit=f[1], ready=int(f[2]), count=int(f[3]), digest=f[4])
    except ValueError:
        return None


def parse_asv(line):
    f = (line or "").split("|")
    if len(f) < 5 or f[0] != "ASV":
        return None
    try:
        return dict(unit=f[1], count=int(f[2]), bytes=int(f[3]), digest=f[4])
    except ValueError:
        return None


def unit_digests(link, timeout=3.0):
    """What each unit says it is holding, straight from ASL."""
    out = {}
    for line in S.status(link, timeout=timeout):
        rec = parse_asl(line)
        if rec is not None:
            out[rec["unit"]] = rec
    return out


def ensure_bank(link, lib, units=("A", "B"), tries=3):
    """Make the boards hold exactly `lib`, or raise BankError.

    The wanted digest is computed here from the bytes, so a caller cannot
    "verify" against a value that was itself copied off the card.  Returns a
    dict with the digest, whether an upload happened, and what each unit said
    before and after.
    """
    want = hashlib.sha256(lib).hexdigest()
    first = unit_digests(link)
    before = first
    uploaded = False
    for _ in range(tries):
        if all(u in before and before[u]["digest"] == want and
               before[u].get("ready", 0) == 1 for u in units):
            return dict(digest=want, uploaded=uploaded, before=first,
                        after=before)
        up, nf, reply, _extras = S.upload(link, lib, bank=1)
        uploaded = True
        if reply is None or not reply.startswith("ASUOK|"):
            raise BankError("upload refused: %r" % (reply,))
        sy, _ = S.sync(link, 1)
        if sy is None or not sy.startswith("ASYOK|"):
            raise BankError("sync refused: %r" % (sy,))
        before = unit_digests(link)
    after = before
    missing = [u for u in units
               if u not in after or after[u]["digest"] != want]
    if missing:
        raise BankError("units %s do not hold %s (they say %s)"
                        % (",".join(missing), want[:16],
                           {u: after.get(u, {}).get("digest", "?")[:16]
                            for u in units}))
    return dict(digest=want, uploaded=uploaded, before=first, after=after)


def run_solution(task_id, solution, data, workdir):
    import subprocess

    path = os.path.join(workdir, "_s211_smoke.txt")
    with open(path, "wb") as f:
        f.write(data)
    cp = subprocess.run(
        [sys.executable, os.path.join(HERE, "bank", "run_solution.py"),
         "--task", str(task_id), "--solution", solution, "--input", path],
        capture_output=True, timeout=5.0)
    if cp.returncode != 0:
        raise RuntimeError(cp.stderr.decode()[:200])
    return cp.stdout


def smoke_ok(rows):
    """The rule, alone: ref must PASS, a wrong solution must not.

    Kept as a pure function so the rule can be tested without a board, and so
    that a caller cannot "fix" a red smoke by widening what counts as pass.
    """
    if len(rows) < 2:
        return False
    ref = [r for r in rows if r["solution"] == "ref"]
    wrong = [r for r in rows if r["solution"] != "ref"]
    if len(ref) != 1 or not wrong:
        return False
    if ref[0]["verdict"] != "PASS":
        return False
    return all(r["verdict"] != "PASS" for r in wrong)


def judge_smoke(link, lib, workdir, tid=1, cid=0, req0=9000,
                solutions=("ref", "wrong0")):
    """One row both ways, on top of ensure_bank.  Returns dict(ok=..., rows=...).

    `ok` is False if the bank had to be repaired?  No: repairing is a normal,
    recorded event -- what is not allowed is judging against something else.
    """
    from bank import tasks as bank

    bank_row = ensure_bank(link, lib)
    case_in = bank.CASES[tid]["cases"][cid].encode("utf-8")
    rows = []
    req = req0
    for sol in solutions:
        sub = run_solution(tid, sol, case_in, workdir)
        reply, receipt, t_rep, t_rec, extras = S.judge_once_bb(
            link, req, tid, cid, sub)
        rows.append(dict(
            req=req, task=tid, case=cid, solution=sol,
            verdict=None if reply is None else reply["verdict"],
            got_sha=None if reply is None else reply["got_sha"].hex(),
            bb_seq=None if receipt is None else receipt["seq"]))
        req += 1
    return dict(ok=smoke_ok(rows), bank=bank_row, rows=rows)
