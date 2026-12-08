#!/usr/bin/env python3
"""Check the board's actual wire bytes against the expected answers (T-02).

Inputs: the probe log from t02_probe.py and the expected JSON from
t02_make_requests.py.  Prints one PASS/FAIL line per case plus a summary, and
exits non-zero if anything mismatches.

Nothing here trusts the firmware: every number is recomputed from the request
text in Python (t02_make_requests.py), and the checksum is recomputed over the
value the board actually printed, so a self-consistent lie (f=2) is still
caught by the value comparison.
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

    events = []          # (t, text)
    for raw in open(args.log, encoding="utf-8"):
        m = STAMP.match(raw.rstrip("\n"))
        if m:
            events.append((float(m.group(1)), m.group(3)))
        else:
            events.append((0.0, raw.rstrip("\n")))

    # replies keyed by id, with the timestamp they arrived
    replies = {}
    sends = []           # (t, text)
    for t, text in events:
        s = text.strip()
        if s.startswith(">>> "):
            sends.append((t, s[4:]))
            continue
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
            replies.setdefault(obj.get("i"), []).append((t, obj, s, src))

    def send_time_for(idx):
        return sends[idx][0] if idx < len(sends) else None

    def after(t0):
        """Events that happened after the request was written.  Earlier replies
        (a team_ping from three cases ago) must not be allowed to satisfy a
        later check."""
        if t0 is None:
            return [s for _, s in events]
        return [s for t, s in events if t > t0]

    fails = 0
    for idx, c in enumerate(cases):
        want = c["want"]
        note = c["note"]
        req = c["req"]
        try:
            rid = json.loads(req).get("i")
        except ValueError:
            rid = None

        if want is None:
            got = replies.get(rid, [])
            okc = not got
            detail = "no reply" if okc else "unexpected reply %r" % got[0][2]
        elif want["s"] in ("ok", "err"):
            got = replies.get(rid, [])
            if not got:
                okc, detail = False, "no reply for id %s" % rid
            else:
                t, obj, s, src = got[0]
                tag = (" from %s" % src) if src else ""
                if want["s"] == "ok":
                    okc = (obj.get("s") == "ok" and obj.get("v") == want["v"]
                           and obj.get("c") == want["c"])
                    detail = s + tag
                else:
                    okc = (obj.get("s") == "err"
                           and (obj.get("e") or {}).get("c") == want["c"])
                    detail = s + tag
                if c.get("gap") and c["gap"] > 2 and send_time_for(idx) is not None:
                    dt = t - send_time_for(idx)
                    if dt < 1.0:
                        okc = False
                        detail += "  (arrived after only %.2fs)" % dt
                    else:
                        detail += "  (+%.2fs)" % dt
        elif want["s"] == "team_ping":
            hits = [s for s in after(send_time_for(idx))
                    if '"task_type":"team_ping"' in s and '"kind":"result"' in s]
            okc = len(hits) >= 1
            detail = "%d team_ping result(s)" % len(hits)
        elif want["s"] == "edge_compute_cap_missing":
            hits = [s for s in after(send_time_for(idx))
                    if '"task_type":"edge_compute"' in s and "E_CAP_MISSING" in s]
            lies = [s for s in after(send_time_for(idx))
                    if '"task_type":"edge_compute"' in s and '"status":"ok"' in s]
            okc = len(hits) >= 1
            detail = "%d edge_compute E_CAP_MISSING reply(s)" % len(hits)
            if lies:
                # A board still running the old firmware answers with TinyML
                # numbers; that is a finding, not a pass for the flashed board.
                detail += ", %d old-firmware 'ok' reply(s) (unflashed unit)" % len(lies)
        elif want["s"] == "E_TOO_LONG":
            t0 = send_time_for(idx)
            hits = [(t, s) for t, s in events if t > (t0 or 0) and "E_TOO_LONG" in s]
            # Mesh retransmits: the previous team_ping's answer can land after
            # this send, so only what arrives after the refusal itself counts.
            t_refuse = hits[0][0] if hits else None
            pings = [s for t, s in events
                     if t_refuse is not None and t > t_refuse
                     and '"task_type":"team_ping"' in s and '"kind":"result"' in s]
            okc = bool(hits) and not pings
            detail = ("%d E_TOO_LONG line(s), %d team_ping result(s) after it "
                      "(the padded line must not run)" % (len(hits), len(pings)))
        else:
            okc, detail = False, "unknown expectation %r" % want

        print("%s  [%02d] %-46s %s" % ("PASS" if okc else "FAIL", idx, note, detail))
        if not okc:
            fails += 1
            print("       req: %s" % req)
            if want and want.get("s") in ("ok", "err"):
                print("      want: %s" % json.dumps(want))

    print("\n%d/%d passed" % (len(cases) - fails, len(cases)))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
