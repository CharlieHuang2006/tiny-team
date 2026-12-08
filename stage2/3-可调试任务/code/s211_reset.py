#!/usr/bin/env python3
"""s211_reset -- bring a hung unit back with the reset pulse that works.

    python3 s211_reset.py            # both units
    python3 s211_reset.py A          # just A

S2-11 item 2 measured the difference: `esptool --after hard_reset chip-id` did
not restart A (its console stayed silent, its mesh gone), while a 0.3 s RTS
pulse on the unit's own port brought it back with the boot banner in 6 s.
The port list is the whitelist; the capture dongle is refused by name.
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import s210_live as L              # noqa: E402


def pulse(port, seconds=12.0, hold=0.3):
    import serial

    if port in L.FORBIDDEN:
        raise RuntimeError("refusing %s: capture dongle" % port)
    s = serial.Serial(port, 115200, timeout=0.2)
    time.sleep(0.3)
    while s.readline():
        pass
    s.setDTR(False)
    s.setRTS(True)
    time.sleep(hold)
    s.setRTS(False)
    seen = []
    end = time.time() + seconds
    while time.time() < end:
        raw = s.readline()
        if not raw:
            continue
        t = raw.decode("ascii", "replace").rstrip()
        if not t:
            continue
        seen.append(t)
        if "MPYBOOT|" in t:
            return True, [x for x in seen if "MPYBOOT" in x or "rst:" in x]
    s.close()
    return False, seen[-3:]


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-11 reset pulse")
    ap.add_argument("units", nargs="*", default=["A", "B"])
    args = ap.parse_args(argv)
    ok = True
    for u in args.units:
        got, ev = pulse(L.UNIT[u])
        print("%s: %s %s" % (u, "up" if got else "NO BOOT", ev))
        ok = ok and got
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
