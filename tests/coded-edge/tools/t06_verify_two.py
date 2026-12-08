#!/usr/bin/env python3
"""T-06: check that BOTH S3 boards answered -- and answered correctly.

t02_verify.py stops at the first reply for a given id, which was right when
only unit A spoke `cc`.  After T-06 puts the same firmware on unit B, one
broadcast gets two `[mesh]` replies with the same `i`, and "both boards are
healthy" is exactly what has to be shown.  So this checker:

  * requires two `[mesh]` replies for every `cc` case in expected.json,
  * requires those two to be byte-identical to each other and to the value
    Python computed in t02_make_requests.py,
  * requires the `[local]` worker's own answers to be absent from `cc` ids
    (the coded harness is what routes `to":"coordinator"`; these requests
    are broadcast),
  * fails if any reply still says `E_UNKNOWN_TYPE` -- that string is what a
    board running the pre-T-02 firmware says, so its presence means one unit
    did not get the flash.

Nothing here trusts the firmware: every expected value comes from
expected.json, produced by an independent Python implementation.
"""
import argparse
import json
import re
import sys

STAMP = re.compile(r"^\[\s*([0-9.]+)s\s*([^\]]*)\]\s?(.*)$")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--expected", required=True)
    args = ap.parse_args()

    cases = json.load(open(args.expected, encoding="utf-8"))

    replies = {}
    unknown_type = []
    for raw in open(args.log, encoding="utf-8", errors="replace"):
        m = STAMP.match(raw.rstrip("\n"))
        text = m.group(3) if m else raw.rstrip("\n")
        s = text.strip()
        src = ""
        for pref in ("[mesh] ", "[local] "):
            if s.startswith(pref):
                src, s = pref.strip("[] "), s[len(pref):]
                break
        if s.startswith('{"k":"r"'):
            try:
                obj = json.loads(s)
            except ValueError:
                continue
            replies.setdefault(obj.get("i"), []).append((src, obj, s))
        if "E_UNKNOWN_TYPE" in s:
            unknown_type.append(s)

    fails = 0
    checked = 0
    print("%-6s %-9s %-6s %-6s %s" % ("id", "replies", "agree", "want", "verdict"))
    for c in cases:
        try:
            rid = json.loads(c["req"]).get("i")
        except ValueError:
            continue
        want = c["want"]
        if want is None or want.get("s") not in ("ok", "err"):
            continue          # silence / legacy-path cases stay t02_verify's job
        checked += 1
        mesh = [r for r in replies.get(rid, []) if r[0] == "mesh"]
        local = [r for r in replies.get(rid, []) if r[0] == "local"]

        if want["s"] == "ok":
            def matches(o):
                return (o.get("s") == "ok" and o.get("v") == want["v"]
                        and o.get("c") == want["c"])
            label = "v=" + want["v"]
        else:
            def matches(o):
                return (o.get("s") == "err"
                        and (o.get("e") or {}).get("c") == want["c"])
            label = "err " + want["c"]

        agree = len(mesh) >= 2 and all(matches(r[1]) for r in mesh) \
            and len(set(r[2] for r in mesh)) == 1
        verdict = "PASS" if agree and not local else "FAIL"
        if verdict == "FAIL":
            fails += 1
            if len(mesh) < 2:
                verdict += "  (%d mesh reply, expected 2 -- one unit silent)" % len(mesh)
            elif local:
                verdict += "  (a [local] reply appeared; not this request's path)"
            else:
                verdict += "  (%s)" % (mesh[0][2] if mesh else "no bytes")
        print("%-6s %-9s %-6s %-6s %s"
              % (rid, "%d mesh" % len(mesh), "yes" if len(mesh) > 1 else "n/a",
                 label, verdict))

    print("\nchecked %d cc cases with a definite answer" % checked)
    if unknown_type:
        print("FAIL: %d reply(s) still say E_UNKNOWN_TYPE -- a board has the old firmware"
              % len(unknown_type))
        for s in unknown_type[:3]:
            print("   " + s)
        fails += 1
    else:
        print("E_UNKNOWN_TYPE: none (both units run the T-02+ firmware)")
    print("RESULT: %s (%d failing case(s))" % ("PASS" if fails == 0 else "FAIL", fails))
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
