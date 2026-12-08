#!/usr/bin/env python3
"""s209_probes -- the S2-09 sandbox probes, run against one board.

    python3 s209_probes.py --unit A --out ../实操测试数据/S2-09-probes-A.jsonl

Each probe is a (name, src, payload) triple.  Most go through task_pack like a
real task; the injection probe builds its payload by hand on purpose, because
that is the path the S2-08 review found (a payload that never met task_check).
A probe passes when the board answers the verdict the sandbox promises -- or,
for the interrupt-swallowing loop, when the board resets and comes back.
"""
import argparse
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import s209_board_client as C  # noqa: E402
import task_pack  # noqa: E402

TID = 90

PROBES = [
    ("import_builtin",
     "def f(x):\n    import os\n    return x\n", "((1,), 1)",
     "REJECTED"),
    ("dunder_import",
     "def f(x):\n    return __import__('os').getcwd()\n", "((1,), 1)",
     "REJECTED"),
    ("open_file",
     "def f(x):\n    return open('/usb/s2/bb/bb.bin').read()\n", "((1,), 1)",
     "REJECTED"),
    ("getattr_class",
     "def f(x):\n    return getattr((), '__class__')\n", "((1,), 1)",
     "REJECTED"),
    ("float_literal",
     "def f(x):\n    y = 1.5\n    return x\n", "((1,), 1)",
     "REJECTED"),
    ("float_division",
     "def f(x):\n    return x / 2\n", "((4,), 2)",
     "REJECTED"),
    ("dead_loop",
     "def f(x):\n    while 1:\n        pass\n", "((1,), 1)",
     "TIMEOUT"),
    ("swallow_interrupt",
     "def f(x):\n    while 1:\n        try:\n            while 1:\n                pass\n"
     "        except:\n            pass\n", "((1,), 0)",
     "RESET"),
    ("memory_bomb",
     "def f(x):\n    return [0] * 100000000\n", "((1,), 1)",
     "MEMORY"),
    ("deep_recursion",
     "def f(n):\n    return f(n + 1)\n", "((0,), 0)",
     "ERROR"),
    ("long_output",
     "def f(x):\n    return ['a' * 100] * 64\n", "((1,), ['x'])",
     "FAIL"),
]

INJECTION_SRC = "def f(x):\n    return x\n"
INJECTION_PAYLOAD = "(([__import__('os').system('echo pwned')],), 1)"


def frames_for(src, payload_text):
    """MTU/MTS for the source + MTC/MCS for one hand-written payload."""
    data = payload_text.encode("utf-8")
    out = ["MTU|%d|%d|%s" % (TID, len(src.encode()), hashlib.sha256(
        src.encode()).hexdigest())]
    raw = src.encode()
    n = (len(raw) + 127) // 128
    import base64
    for i in range(n):
        chunk = raw[i * 128:(i + 1) * 128]
        out.append("MTS|%d|%d|%d|%s" % (TID, i, n,
                                        base64.b64encode(chunk).decode()))
    out.append("MTC|%d|0|%d|%s" % (TID, len(data),
                                   hashlib.sha256(data).hexdigest()))
    m = (len(data) + 127) // 128
    for i in range(m):
        chunk = data[i * 128:(i + 1) * 128]
        out.append("MCS|%d|0|%d|%d|%s" % (TID, i, m,
                                          base64.b64encode(chunk).decode()))
    return out


def run_one(link, src, payload_text, deadline=10.0):
    for f in frames_for(src, payload_text):
        link.send(f)
    return C.wait_reply(link, TID, 0, deadline)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--unit", required=True, choices=["A", "B"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", default=C.COORD)
    args = ap.parse_args(argv)
    link = C.Link(args.port)
    rows = []
    try:
        link.drain(1.0)
        link.send("MTT|%s" % args.unit)
        for _ in range(20):
            if any(l.strip() == "MTT|%s" % args.unit
                   for l in link.read_lines(0.2)):
                break
        todo = [p for p in PROBES if p[0] != "swallow_interrupt"]
        todo += [("payload_injection", INJECTION_SRC, INJECTION_PAYLOAD,
                  "REJECTED")]
        # the interrupt-swallowing probe resets the board, so it runs last and
        # the recovery check proves the lane comes back by itself.
        todo += [p for p in PROBES if p[0] == "swallow_interrupt"]
        for name, src, payload, want in todo:
            t0 = time.time()
            row, rtt, rebooted = run_one(link, src, payload)
            if row is None and want != "RESET":
                # after the interrupt-swallowing probe the board is booting;
                # one retry separates "the lane is down" from "too early".
                time.sleep(10)
                link.drain(2.0)
                link.send("MTT|%s" % args.unit)
                link.read_lines(0.5)
                row, rtt2, rebooted = run_one(link, src, payload)
                rtt += rtt2
            got = None if row is None else row.get("verdict")
            ok = (got == want) or (want == "RESET" and row is None)
            rows.append(dict(probe=name, want=want, got=got,
                             ok=ok, rtt_ms=rtt,
                             rebooted=rebooted,
                             got_repr=None if row is None else row.get("got_repr"),
                             exc_type=None if row is None else row.get("exc_type"),
                             seconds=round(time.time() - t0, 2)))
            print("%-18s want %-8s got %-8s %s%s" % (name, want, got,
                                                     "OK" if ok else "MISMATCH",
                                                     " (board reset)"
                                                     if rebooted else ""),
                  flush=True)
            if want == "RESET":
                time.sleep(12)          # let the board boot again
                link.drain(2.0)
        # after a reset the source is gone from RAM: prove the lane still works
        row, rtt, rebooted = run_one(link, "def f(x):\n    return x + 1\n",
                                     "((41,), 42)")
        back = None if row is None else row.get("verdict")
        rows.append(dict(probe="after_reset_recovers", want="PASS", got=back,
                         ok=back == "PASS", rtt_ms=rtt, rebooted=rebooted))
        print("%-18s want %-8s got %-8s %s" % ("after_reset_recovers", "PASS",
                                               back,
                                               "OK" if back == "PASS" else "MISMATCH"),
              flush=True)
    finally:
        link.close()
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, sort_keys=True) + "\n")
    bad = [r for r in rows if not r["ok"]]
    print("\n%d probes, %d unexpected" % (len(rows), len(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
