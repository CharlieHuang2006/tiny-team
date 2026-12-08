"""s205_ping -- the 120 s team_ping regression after the judge lane.

One ping every 5 s, each addressed to both S3s through the coordinator; a
reply carries `"unit":"A"` or `"unit":"B"`.  The work order asks for at least
24/25 on each board -- fewer means the judge lane took something away from the
lane that was already working.

    python3 s205_ping.py --out ../实操测试数据/S2-05-ping.json
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import judge_serial as S   # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=S.PORTS["coord"])
    ap.add_argument("--seconds", type=float, default=120.0)
    ap.add_argument("--gap", type=float, default=5.0)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    sent = 0
    replies = {"A": 0, "B": 0}
    seen = {}                  # ping id -> units that answered it (dedup)
    lat = []
    started = time.time()
    with S.Link(args.port) as link:
        link.drain(0.5)
        pid = 1
        while time.time() - started < args.seconds:
            t0 = time.time()
            link.send(json.dumps({"kind": "task", "task_type": "team_ping",
                                  "id": pid}))
            sent += 1
            my_id = pid
            pid += 1
            window_seen = set()
            deadline = t0 + args.gap
            while time.time() < deadline:
                line = link.readline(0.1)
                if not line or not line.startswith("[mesh]"):
                    continue
                if '"team_ping"' not in line:
                    continue
                for unit in ("A", "B"):
                    if '"unit":"%s"' % unit in line and unit not in window_seen:
                        window_seen.add(unit)
                        seen.setdefault(my_id, set()).add(unit)
                        lat.append((unit, time.time() - t0))

        for units in seen.values():
            for u in units:
                replies[u] += 1

    def med(unit):
        xs = sorted(t for u, t in lat if u == unit)
        return round(1000 * xs[len(xs) // 2], 1) if xs else None

    out = dict(sent=sent, seconds=round(time.time() - started, 1),
               replies=replies, median_ms={"A": med("A"), "B": med("B")},
               pass_a=replies["A"] >= 24, pass_b=replies["B"] >= 24)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, sort_keys=True)
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0 if out["pass_a"] and out["pass_b"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
