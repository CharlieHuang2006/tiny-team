"""Generate the judge vectors.

A vector is a self-contained little world:

    {"name", "note", "entries": [[task, case, norm, sha_hex], ...],
     "frames": [...], "reply": "<ASR/ASM line>" | null, "reject": "FrameError"}

``reply: null`` + ``reject`` means the frames must be refused outright -- no
verdict at all, which is different from ERROR (a verdict on a bad request).

    python3 vectors/gen_vectors.py          # write the files
    python3 vectors/gen_vectors.py --check  # exit 1 if any file drifted
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import judge_model as J  # noqa: E402

NORM = {"exact": J.NORM_EXACT, "rstrip_lines": J.NORM_RSTRIP}


def entry(task, case, norm, out: bytes):
    return [task, case, norm, J.out_hash(NORM[norm], out).hex()]


def lib(entries):
    return J.pack_library([(t, c, NORM[n], bytes.fromhex(h))
                           for t, c, n, h in entries])


def run(frames, library):
    s = J.Session(library, "B")
    replies = []
    for fr in frames:
        r = s.feed(fr)
        if r:
            replies.append(r)
    return replies


def make(name, note, entries, frames, inject=None):
    library = lib(entries)
    try:
        replies = run(frames, library)
    except J.FrameError as e:
        raise AssertionError("%s: %s" % (name, e))
    if len(replies) != 1:
        raise AssertionError("%s produced %d replies" % (name, len(replies)))
    got = replies[0].decode("ascii").rstrip("\n")
    if inject:
        parsed = J.parse(replies[0])
        a = dict(verdict=parsed["verdict"], got_sha=parsed["got_sha"], judge="A")
        b = dict(verdict=parsed["verdict"], got_sha=parsed["got_sha"], judge="B")
        (a if inject["judge"] == "A" else b)["verdict"] = inject["verdict"]
        got = J.assemble_reply(parsed["req"], parsed["task"], parsed["case"],
                               a, b).decode("ascii").rstrip("\n")
    doc = dict(name=name, note=note, entries=entries,
               frames=[f.decode("ascii") for f in frames], reply=got)
    if inject:
        doc["inject"] = inject
    return doc


def reject(name, note, entries, frames):
    return dict(name=name, note=note, entries=entries,
                frames=[f.decode("ascii") for f in frames], reply=None,
                reject="FrameError")


def cases():
    c = []
    c.append(make("01-exact-pass", "exact: identical bytes",
                  [entry(1, 0, "exact", b"abc\n")],
                  J.frames_for_submission(1, 1, 0, b"abc\n")))
    c.append(make("02-exact-fail", "exact: one character different",
                  [entry(1, 0, "exact", b"abc\n")],
                  J.frames_for_submission(2, 1, 0, b"abd\n")))
    c.append(make("03-rstrip-forgives-trailing-spaces",
                  "rstrip_lines: trailing spaces are forgiven",
                  [entry(2, 0, "rstrip_lines", b"a\nb\n")],
                  J.frames_for_submission(3, 2, 0, b"a   \nb\t\n")))
    c.append(make("04-rstrip-forgives-crlf",
                  "rstrip_lines: CRLF is forgiven",
                  [entry(2, 1, "rstrip_lines", b"x\ny\n")],
                  J.frames_for_submission(4, 2, 1, b"x\r\ny\r\n")))
    c.append(make("05-rstrip-does-not-forgive-content",
                  "rstrip_lines: a changed character is still FAIL",
                  [entry(2, 2, "rstrip_lines", b"a\nb\n")],
                  J.frames_for_submission(5, 2, 2, b"a\nc\n")))
    c.append(make("06-rstrip-forgives-trailing-blank-lines",
                  "rstrip_lines: trailing empty lines are forgiven",
                  [entry(2, 3, "rstrip_lines", b"z\n")],
                  J.frames_for_submission(6, 2, 3, b"z\n\n\n")))
    c.append(make("07-exact-missing-final-newline-fails",
                  "exact: the final newline is part of the answer",
                  [entry(1, 1, "exact", b"abc\n")],
                  J.frames_for_submission(7, 1, 1, b"abc")))
    c.append(make("08-unknown-task", "a task the library does not have",
                  [entry(1, 0, "exact", b"abc\n")],
                  J.frames_for_submission(8, 99, 0, b"abc\n")))
    c.append(make("09-unknown-case", "a case the library does not have",
                  [entry(1, 0, "exact", b"abc\n")],
                  J.frames_for_submission(9, 1, 7, b"abc\n")))
    c.append(make("10-empty-pass", "the empty answer can be the right answer",
                  [entry(3, 0, "exact", b"")],
                  J.frames_for_submission(10, 3, 0, b"")))
    c.append(make("11-empty-fail", "empty is not always right",
                  [entry(3, 1, "exact", b"x\n")],
                  J.frames_for_submission(11, 3, 1, b"")))

    long_ok = b"".join(b"line %03d\n" % i for i in range(30))       # ~300 B
    c.append(make("12-two-fragments-pass", "300 B submission, three fragments",
                  [entry(4, 0, "exact", long_ok)],
                  J.frames_for_submission(12, 4, 0, long_ok)))
    big = b"".join(b"row %04d of the answer\n" % i for i in range(30))  # ~700 B
    c.append(make("13-six-fragments-pass", "700 B submission, six fragments",
                  [entry(4, 1, "exact", big)],
                  J.frames_for_submission(13, 4, 1, big)))
    c.append(make("14-two-fragments-fail", "long submission, last line wrong",
                  [entry(4, 0, "exact", long_ok)],
                  J.frames_for_submission(14, 4, 0, long_ok[:-2] + b"X\n")))

    f15 = J.frames_for_submission(15, 1, 0, b"abc\n")
    f15[0] = J.request_frame(15, 1, 0, b"abcd\n")
    c.append(make("15-length-mismatch-error",
                  "header length disagrees with what arrived",
                  [entry(1, 0, "exact", b"abc\n")], f15))

    f16 = J.frames_for_submission(16, 1, 0, b"abc\n")
    parts = f16[0].decode("ascii").split("|")
    parts[5] = "00" * 32 + "\n"
    f16[0] = "|".join(parts).encode("ascii")
    c.append(make("16-sha-mismatch-error",
                  "header digest disagrees with what arrived",
                  [entry(1, 0, "exact", b"abc\n")], f16))

    f17 = J.frames_for_submission(17, 4, 0, long_ok)
    c.append(reject("17-fragment-count-changed",
                    "the fragment count changes mid-request",
                    [entry(4, 0, "exact", long_ok)],
                    [f17[0], f17[1], J._line(["AS1", 17, 1, 9, "QUJD"])]))
    c.append(reject("18-fragment-for-unknown-request",
                    "a fragment with no request in front of it",
                    [entry(1, 0, "exact", b"abc\n")],
                    [J._line(["AS1", 55, 0, 1, "YWJj"])]))
    c.append(reject("19-oversize-frame",
                    "a base64 chunk longer than 128 bytes",
                    [entry(4, 0, "exact", long_ok)],
                    [J.frames_for_submission(19, 4, 0, long_ok)[0],
                     J._line(["AS1", 19, 0, 1, "A" * 200])]))

    two = J.frames_for_submission(20, 4, 0, long_ok)
    c.append(make("20-out-of-order-fragments", "fragments 2, 0, 1",
                  [entry(4, 0, "exact", long_ok)],
                  [two[0], two[3], two[1], two[2]]))
    c.append(make("21-duplicate-fragment", "the same fragment twice",
                  [entry(4, 0, "exact", long_ok)],
                  [two[0], two[1], two[1], two[2], two[3]]))
    c.append(make("22-request-interrupts-request",
                  "a second request arrives before the first finished",
                  [entry(1, 0, "exact", b"abc\n")],
                  J.frames_for_submission(22, 1, 0, long_ok)[:2] +
                  J.frames_for_submission(23, 1, 0, b"abc\n")[:1]))
    c.append(make("23-mismatch-a-fail-b-pass", "A says FAIL, B says PASS",
                  [entry(1, 0, "exact", b"abc\n")],
                  J.frames_for_submission(24, 1, 0, b"abc\n"),
                  inject=dict(judge="A", verdict="FAIL")))
    c.append(make("24-mismatch-a-pass-b-fail", "A says PASS, B says FAIL",
                  [entry(1, 0, "exact", b"abc\n")],
                  J.frames_for_submission(25, 1, 0, b"abc\n"),
                  inject=dict(judge="B", verdict="FAIL")))
    c.append(make("25-mismatch-a-unknown-b-pass",
                  "A cannot find it, B passes it",
                  [entry(1, 0, "exact", b"abc\n")],
                  J.frames_for_submission(26, 1, 0, b"abc\n"),
                  inject=dict(judge="A", verdict="UNKNOWN")))
    return c


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)

    bad = 0
    made = 0
    for case in cases():
        path = os.path.join(HERE, case["name"] + ".json")
        body = json.dumps(case, indent=1, ensure_ascii=False) + "\n"
        if args.check:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    old = f.read()
            except FileNotFoundError:
                old = ""
            if old != body:
                print("MISMATCH %s" % path)
                bad += 1
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
        made += 1
    print("%s %d vectors" % ("checked" if args.check else "wrote", made))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

