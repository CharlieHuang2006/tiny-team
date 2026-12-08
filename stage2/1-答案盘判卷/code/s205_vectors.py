"""s205_vectors -- replay the 25 S2-04 vectors over the real link.

The expected line is not copied from the JSON.  It is composed the way the
deployed system composes it: two judge sessions (A and B) each feed the same
frames, and their two replies go through judge_model.assemble_reply -- the
same rule jl_pair() implements on the coordinator.  A vector that carries an
``inject`` block is reproduced by arming the board-side test hook (ASJ) for one
verdict, which is how a disagreement is produced without touching the card.

    python3 s205_vectors.py --out ../实操测试数据/S2-05-vectors.txt
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import judge_model as J          # noqa: E402
import judge_serial as S         # noqa: E402

VEC_DIR = os.path.join(HERE, "vectors")
NORM = {"exact": J.NORM_EXACT, "rstrip_lines": J.NORM_RSTRIP}


def load(case):
    entries = [(t, c, NORM[n], bytes.fromhex(sha))
               for t, c, n, sha in case["entries"]]
    return J.pack_library(entries)


def expect(case):
    """(expected line or None, req) from the two-judge model."""
    lib = load(case)
    sessions = {"A": J.Session(lib, "A"), "B": J.Session(lib, "B")}
    replies = {"A": None, "B": None}
    for fr in case["frames"]:
        for who, sess in sessions.items():
            try:
                r = sess.feed(fr.encode("ascii"))
            except J.FrameError:
                r = None
            if r is not None:
                replies[who] = r

    inject = case.get("inject")
    if inject and replies.get(inject["judge"]):
        p = J.parse(replies[inject["judge"]])
        replies[inject["judge"]] = J.reply_frame(
            p["req"], p["task"], p["case"], inject["verdict"],
            p["got_sha"], p["judge"])

    a = J.parse(replies["A"]) if replies["A"] else None
    b = J.parse(replies["B"]) if replies["B"] else None
    if a is None and b is None:
        return None, None
    req = (a or b)["req"]
    task = (a or b)["task"]
    case_id = (a or b)["case"]
    line = J.assemble_reply(req, task, case_id, a, b).decode("ascii").rstrip("\n")
    return line, req


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", default=S.PORTS["coord"])
    ap.add_argument("--only", default=None, help="substring of a vector name")
    args = ap.parse_args(argv)

    files = sorted(f for f in os.listdir(VEC_DIR) if f.endswith(".json"))
    raw_path = os.path.splitext(args.out)[0] + ".log"
    raw = open(raw_path, "w", encoding="utf-8")

    rows = []
    matched = mismatch = unexpected = 0
    started = time.time()
    last_lib = None

    with S.Link(args.port) as link:
        link.echo = lambda line: raw.write("%.3f %s\n" % (time.time(), line))
        link.drain(0.5)
        for fn in files:
            case = json.load(open(os.path.join(VEC_DIR, fn), encoding="utf-8"))
            if args.only and args.only not in case["name"]:
                continue
            want, req = expect(case)
            got = None
            note = ""

            # Each vector is defined against its own little library, so the
            # boards have to hold that library before the frames mean what the
            # vector says they mean.  Upload only when it actually changed.
            lib = load(case)
            if lib != last_lib:
                sha, nf, up, _ = S.upload(link, lib, bank=1)
                sy, _ = S.sync(link, 1)
                up_ok = up is not None and up.startswith("ASUOK|1|")
                sy_ok = sy is not None and sy.startswith("ASYOK|1|")
                note += "lib=%s up=%s sync=%s; " % (sha[:8], up_ok, sy_ok)
                if not (up_ok and sy_ok):
                    note += "LIBRARY NOT READY; "
                last_lib = lib

            if case.get("inject"):
                S.arm_bad_verdict(link, case["inject"]["judge"], 1,
                                  case["inject"]["verdict"])
                time.sleep(0.2)

            if want is None:
                # The frames must be refused.  A broken frame is not a request:
                # no reply for it may appear.
                for fr in case["frames"]:
                    try:
                        link.send(fr)
                    except ValueError:
                        link.send(fr, allow_long=True)
                    time.sleep(S.FRAME_GAP)
                deadline = time.time() + 2.5
                while time.time() < deadline:
                    line = link.readline(0.2)
                    if line and line.startswith(("ASR|", "ASM|")):
                        parts = line.split("|")
                        if len(parts) > 1 and parts[1] == str(req):
                            got = line
                            break
                        unexpected += 1
                ok = got is None
                note = "refused, no reply" if ok else "REPLIED: " + got
            else:
                for attempt in range(2):
                    for fr in case["frames"]:
                        try:
                            link.send(fr)
                        except ValueError:
                            link.send(fr, allow_long=True)
                        time.sleep(S.FRAME_GAP)
                    deadline = time.time() + 8.0
                    while time.time() < deadline:
                        line = link.readline(0.3)
                        if line is None:
                            continue
                        if line.startswith(("ASR|", "ASM|")):
                            parts = line.split("|")
                            if len(parts) > 1 and parts[1] == str(req):
                                got = line
                                break
                            unexpected += 1
                    if got is not None:
                        break
                if attempt and got is not None:
                    note += "reply on retry %d; " % (attempt + 1)
                ok = got == want
                if got is None:
                    note = "no reply (wanted %s)" % want
                elif not ok:
                    note = "got %s" % got

            if ok:
                matched += 1
                verdict = "ok"
            else:
                mismatch += 1
                verdict = "MISMATCH"
            rows.append((case["name"], verdict, want, got, note))
            print("%-30s %-8s %s" % (case["name"], verdict, note))
            link.drain(0.15)

    total = len(rows)
    elapsed = time.time() - started
    with open(args.out, "w", encoding="utf-8") as f:
        f.write("# S2-05 vectors over the real link\n")
        f.write("# port %s; expected = judge_model with two judge sessions "
                "(A and B) composed by assemble_reply\n" % args.port)
        f.write("# %d vectors, %.1f s\n\n" % (total, elapsed))
        for name, verdict, want, got, note in rows:
            f.write("%-30s %-8s want=%s\n" % (name, verdict, want))
            f.write("%-30s %-8s got =%s\n" % ("", "", got))
            if note:
                f.write("%-30s %-8s note=%s\n" % ("", "", note))
        f.write("\nsummary: %d ok, %d mismatch, %d unexpected lines, %.1f s\n"
                % (matched, mismatch, unexpected, elapsed))
    raw.close()
    print("summary: %d ok, %d mismatch, %d unexpected (%.1f s)"
          % (matched, mismatch, unexpected, elapsed))
    print("evidence: %s (%d B)" % (args.out, os.path.getsize(args.out)))
    return 0 if mismatch == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

