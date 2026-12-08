#!/usr/bin/env python3
"""T-06: check both S3 boards answered, allowing for probes that lost a child.

`t06_verify_two.py` is the strict check: two byte-identical `[mesh]` replies for
one case inside one probe.  The mesh drops one child for tens of seconds at a
time (see coded/README.md, "实板上网不稳定的处理"), so a single probe is often
one reply short even though the firmware is fine.

Nothing was reflashed between the probes handed to this script, so it unions
them:

  * PASS   - at least one probe saw >= 2 byte-identical replies that equal the
             value Python computed in expected.json: both boards ran the case;
  * PARTIAL- every probe that answered got the right bytes, but always a single
             reply: correct, "both boards" not shown for that case;
  * FAIL   - wrong bytes, units disagreeing inside one probe, a `[local]` reply
             on a broadcast case, or any E_UNKNOWN_TYPE (old firmware).

The reply line carries no unit id in the T-02+ firmware, so "2 replies" is the
only in-band evidence that two boards computed the case; that is why a missing
second reply is reported as PARTIAL instead of being waved through.
"""
import argparse
import json
import re
import sys

STAMP = re.compile(r"^\[\s*([0-9.]+)s\s*([^\]]*)\]\s?(.*)$")


def load(log, out, unknown_type):
    """Collect {id: [(src, reply_text)]} for one probe log."""
    for raw in open(log, encoding="utf-8", errors="replace"):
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
            out.setdefault(obj.get("i"), []).append((src, obj, s))
        if "E_UNKNOWN_TYPE" in s:
            unknown_type.append(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", nargs="+", required=True)
    ap.add_argument("--expected", required=True)
    args = ap.parse_args()

    cases = json.load(open(args.expected, encoding="utf-8"))
    replies = []
    unknown_type = []
    for log in args.logs:
        one = {}
        load(log, one, unknown_type)
        replies.append(one)

    fails = checked = both = one_unit = 0
    print("%-6s %-18s %-6s %s" % ("id", "replies/probe", "want", "verdict"))
    for c in cases:
        try:
            rid = json.loads(c["req"]).get("i")
        except ValueError:
            continue
        want = c["want"]
        if want is None or want.get("s") not in ("ok", "err"):
            continue
        checked += 1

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

        per_probe = []
        local = False
        bad = ""
        for one in replies:
            rows = one.get(rid, [])
            mesh = [r for r in rows if r[0] == "mesh"]
            local = local or any(r[0] == "local" for r in rows)
            per_probe.append(len(mesh))
            if mesh and len(set(r[2] for r in mesh)) != 1:
                bad = "units disagree inside one probe"
            elif mesh and not all(matches(r[1]) for r in mesh):
                bad = mesh[0][2]

        best = max(per_probe) if per_probe else 0
        if bad or local or best == 0:
            fails += 1
            verdict = "FAIL  (%s)" % (
                "a [local] reply appeared; not this path" if local else
                bad or "no mesh reply in any probe")
        elif best >= 2:
            both += 1
            verdict = "PASS  (both boards answered)"
        else:
            one_unit += 1
            verdict = "PARTIAL  (single reply in every probe)"

        print("%-6s %-18s %-6s %s"
              % (rid, "".join(str(n) for n in per_probe), label, verdict))

    print("\nchecked %d cc cases; both boards %d, one board %d, failing %d"
          % (checked, both, one_unit, fails))
    if unknown_type:
        print("FAIL: %d reply(s) still say E_UNKNOWN_TYPE -- a board has the old "
              "firmware" % len(unknown_type))
        for s in unknown_type[:3]:
            print("   " + s)
        fails += 1
    else:
        print("E_UNKNOWN_TYPE: none (both units run the T-02+ firmware)")
    ok = fails == 0 and both == checked
    print("RESULT: %s  (%d/%d cases shown on both boards)"
          % ("PASS" if ok else ("FAIL" if fails else "PARTIAL"), both, checked))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
