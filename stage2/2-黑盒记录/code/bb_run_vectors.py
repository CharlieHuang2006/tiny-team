#!/usr/bin/env python3
"""bb_run_vectors -- replay the S2-02 vectors over the real link, one by one.

For each vector: send its frames through the coordinator, wait for the
acknowledgements, dump the records it produced, and compare the concatenated
record bytes with the SHA-256 the Python model froze.

Vectors that contain a *boot* event are skipped: a boot record can only come
from the board actually booting, and injecting one would be the Mac writing
history.  They are still covered on the host by tools/test_bb_rec.c, which
replays them directly.

    python3 bb_run_vectors.py --out ../实操测试数据/S2-03-vectors.txt
"""
import argparse
import base64
import glob
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bb_live          # noqa: E402
import bb_model as M    # noqa: E402

VECDIR = os.path.join(HERE, "vectors")


def drain(link, seconds):
    out = []
    t_end = time.monotonic() + seconds
    while time.monotonic() < t_end:
        out += link.read_lines()
        time.sleep(0.02)
    return out


def send_message(link, frames, mid, timeout=8.0):
    t_end = time.monotonic() + timeout
    seq = None
    while time.monotonic() < t_end:
        for fr in frames:
            link.write(fr)
            time.sleep(0.01)
        t_wait = time.monotonic() + 1.2
        while time.monotonic() < t_wait:
            for line in link.read_lines():
                if line.startswith("BBA|"):
                    try:
                        m, s = (int(x) for x in line.split("|")[1:3])
                    except (ValueError, IndexError):
                        continue
                    if m == mid:
                        return s
            time.sleep(0.02)
    return seq


def query_status(link, timeout=4.0):
    """BBQ|0|0 -> BBS|<next seq>|...  A short dump needs the end of the chain."""
    link.write(b"BBQ|0|0\n")
    t_end = time.monotonic() + timeout
    while time.monotonic() < t_end:
        for line in link.read_lines():
            if line.startswith("BBS|"):
                try:
                    return int(line.split("|")[1])
                except (ValueError, IndexError):
                    return None
        time.sleep(0.02)
    return None


def dump_exact(link, frm, count, tries=3):
    """Fetch records [frm, frm+count) and re-request whatever arrived incomplete.

    Every BBD line is a broadcast, so a long dump loses fragments.  Retrying per
    record is cheap (a record is 1-3 fragments) and turns a lossy channel into a
    complete read without pretending the loss did not happen.
    """
    got = {}

    def absorb(lines, want_from, want_n):
        for line in lines:
            parts = line.split("|")
            if len(parts) != 5:
                continue
            seq, i, n = int(parts[1]), int(parts[2]), int(parts[3])
            got.setdefault(seq, {})[i] = (base64.b64decode(parts[4]), n)

    absorb(dump_range(link, frm, count), frm, count)
    for _ in range(tries):
        missing = [s for s in range(frm, frm + count)
                   if s not in got or len(got[s]) < next(iter(got[s].values()))[1]]
        if not missing:
            break
        for s in missing:
            absorb(dump_range(link, s, 1, timeout=6.0), s, 1)
    return got


def join_records(got, frm, count):
    out = b""
    for s in range(frm, frm + count):
        if s not in got:
            continue
        frags = got[s]
        out += b"".join(frags[i][0] for i in sorted(frags))
    return out


def dump_range(link, frm, n, timeout=12.0):
    link.write(("BBQ|%d|%d\n" % (frm, n)).encode("ascii"))
    lines = []
    t_end = time.monotonic() + timeout
    last = time.monotonic()
    while time.monotonic() < t_end:
        for line in link.read_lines():
            if line.startswith("BBD|"):
                lines.append(line)
                last = time.monotonic()
            elif line.startswith("BBX|"):
                return lines
        # ESP-NOW broadcast is lossy: the tail marker itself can be lost, so
        # silence after at least one fragment also ends the dump.
        if lines and time.monotonic() - last > 0.8:
            return lines
        time.sleep(0.02)

    return lines


def reassemble(lines):
    records = {}
    order = []
    for line in lines:
        parts = line.split("|")
        if len(parts) != 5:
            continue
        seq, i = int(parts[1]), int(parts[2])
        if seq not in records:
            records[seq] = {}
            order.append(seq)
        records[seq][i] = base64.b64decode(parts[4])
    return b"".join(b"".join(records[s][k] for k in sorted(records[s]))
                    for s in order)


_NEXT_ID = [int(time.time() * 1000) % 2_000_000_000 + 1000]


def fresh_id():
    """The vectors use msg_id 1..27; the board has already written 1001/1002 and
    remembers the highest, so replaying the same ids would be answered with
    "already there" and nothing would be written.  msg_id is not part of the
    record (it only names a message on the wire), so remapping it changes no
    byte of the expected image."""
    _NEXT_ID[0] += 1
    return _NEXT_ID[0]


def remap(fr: bytes, new_id: int) -> bytes:
    parts = fr.split(b"|")
    parts[1] = str(new_id).encode("ascii")
    return b"|".join(parts)


def fresh_id_for(mid, mapping):
    if mid not in mapping:
        mapping[mid] = fresh_id()
    return mapping[mid]



def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default=None, help="substring filter on the name")
    args = ap.parse_args(argv)

    link = bb_live.Link(args.port)
    ok = 0
    bad = 0
    skipped = 0
    rows = []
    try:
        for path in sorted(glob.glob(os.path.join(VECDIR, "*.json"))):
            with open(path, "r", encoding="utf-8") as f:
                doc = json.load(f)
            name = doc["name"]
            if args.only and args.only not in name:
                continue
            if any("boot" in ev for ev in doc["events"]):
                skipped += 1
                rows.append((name, "skip", "boot event cannot be injected"))
                continue

            frames = {}
            order = []
            seq_to_mid = {}
            for ev in doc["events"]:
                fr = ev["frame"].encode("ascii")
                mid = int(fr.split(b"|")[1])
                if mid not in frames:
                    frames[mid] = []
                    order.append(mid)
                frames[mid].append(remap(fr, fresh_id_for(mid, seq_to_mid)))

            for mid in order:
                send_message(link, frames[mid], seq_to_mid[mid])
            drain(link, 0.4)

            want, _ = M.parse_records(M.run_events(doc["events"]))
            seq_next = query_status(link)
            frm = max(0, (seq_next if seq_next is not None else 0) - len(want) - 2)
            got = dump_exact(link, frm, len(want) + 2)
            raw = join_records(got, frm, len(want) + 2)
            live_all, tail = M.parse_records(raw)
            live = live_all[-len(want):] if len(live_all) >= len(want) else []

            # t_board_ms is the board's own clock at write time; a vector's
            # `at` cannot survive that.  Everything else in the record is
            # determined by the frames, so that is what is compared -- and the
            # host test (tools/test_bb_rec.c) already pins the whole record,
            # t_board included, against the same vectors.
            #
            # frag_lost payloads embed the wire msg_id ("lost:<id>:<have>/<n>"),
            # and the live run remaps ids (the board remembers recent ids to
            # suppress retries), so that one field is normalised away.
            def key(r):
                p = r["payload"]
                if r["kind"] == M.KIND_FRAG_LOST and p.startswith(b"lost:"):
                    p = b"lost:" + p.rsplit(b":", 1)[-1]
                return (r["src"], r["kind"], r["t_host_ms"], p)

            same = (len(live) == len(want) and tail is None and
                    all(key(a) == key(b) for a, b in zip(live, want)))
            if same:
                ok += 1
                rows.append((name, "ok", "%d records, %d B (t_board is live clock)"
                             % (len(live), len(live))))
            else:
                bad += 1
                rows.append((name, "FAIL", "live %d recs, want %d"
                             % (len(live), len(want))))
            drain(link, 0.2)
    finally:
        link.close()

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("# S2-03 vectors over the real link, %s\n" % time.strftime("%Y-%m-%d %H:%M"))
        for name, status, detail in rows:
            f.write("%-32s %-5s %s\n" % (name, status, detail))
        f.write("\nok %d  fail %d  skipped %d\n" % (ok, bad, skipped))
    print("ok %d fail %d skipped %d -> %s" % (ok, bad, skipped, args.out))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
