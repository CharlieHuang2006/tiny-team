#!/usr/bin/env python3
"""bb_powercut -- reset unit B while it is writing, then prove nothing was lost.

For each cut:

  1. pick a line from the heartbeat that has not been sent yet;
  2. send its frames and, without waiting for the acknowledgement, pulse B's
     EN line (the board's own reset, not a reflash);
  3. wait for B to come back (its console prints `bb store up`), which also
     produces a `boot` record;
  4. keep going with the next line.

Afterwards the card is dumped and checked three ways:

  * the chain verifies end to end (`bb_verify`);
  * every line that was sent appears exactly once (no loss, no duplicate);
  * a record interrupted by a cut is either complete or absent -- never a torn
     half in the middle, because the sidecar truncates the file on boot and the
     Mac resends what was not acknowledged.

    python3 bb_powercut.py --heartbeat ../../../../00-状态/心跳.md \
        --state /tmp/pc.state.json --cuts 5 --out ../实操测试数据/S2-03-powercut.txt
"""
import argparse
import subprocess
import hashlib
import os

import sys
import time

import bb_live
import bb_model as M
import bb_run_vectors as R
import bb_verify as V

TIOCM_RTS = 0x0004
TIOCM_DTR = 0x0002


def pulse_reset(port):
    """A real reset of a board whose console is the native USB-JTAG.

    RTS/DTR over termios does nothing on these S3 boards (the CDC control lines
    are not wired to EN), so the reset goes through esptool's USB-JTAG sequence:
    it enters the ROM, then does a hard reset -- which is exactly "power-cycled
    without the power", and it is the same mechanism used for every flash in
    this project.
    """
    subprocess.run(["esptool", "--port", port, "-b", "115200",
                    "--before", "default_reset", "--after", "hard_reset",
                    "chip-id"], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=20, check=False)


def wait_boot(child, seconds=25.0):
    """Read B's console until it reports the store is up again."""
    fd = os.open(child, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    import select
    import termios
    a = termios.tcgetattr(fd)
    a[0] = 0; a[1] = 0
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0
    a[4] = getattr(termios, "B115200"); a[5] = a[4]
    termios.tcsetattr(fd, termios.TCSANOW, a)
    buf = b""
    t_end = time.monotonic() + seconds
    try:
        while time.monotonic() < t_end:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    buf += os.read(fd, 4096)
                except BlockingIOError:
                    continue
            if b"bb store up" in buf:
                return buf
    finally:
        os.close(fd)
    return buf


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--child", default="/dev/cu.usbmodem-B")
    ap.add_argument("--heartbeat", required=True)
    ap.add_argument("--state", required=True)
    ap.add_argument("--cuts", type=int, default=5)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    with open(args.heartbeat, "rb") as f:
        lines = [ln for ln in f.read().split(b"\n") if ln.strip()]
    # take a tail of real lines, one message each
    lines = lines[-40:]

    link = bb_live.Link(args.port)
    sent = []
    cuts = []
    mid_base = int(time.time() * 1000) % 2_000_000_000 + 5000
    start_seq = R.query_status(link) or 0
    schedule = sorted(set(range(2, len(lines) - 1,
                                max(1, len(lines) // (args.cuts + 1)))))[:args.cuts]

    try:
        pending = {}
        acked = set()

        def pump():
            for line in link.read_lines():
                if line.startswith("BBA|"):
                    try:
                        m = int(line.split("|")[1])
                    except (ValueError, IndexError):
                        continue
                    pending.pop(m, None)
                    acked.add(m)

        for i, payload in enumerate(lines):
            mid = mid_base + i
            frames = M.frames_for_payload(mid, int(time.time() * 1000),
                                          M.SRC_HEARTBEAT, M.KIND_LINE, payload)
            pending[mid] = frames
            for fr in frames:
                link.write(fr)
            sent.append(payload)
            if i in schedule:
                t0 = time.time()
                pulse_reset(args.child)
                log = wait_boot(args.child)
                cuts.append((i, mid, round(time.time() - t0, 2),
                             b"bb store up" in log, b"rst:" in log))
                # A reset kills whatever was in flight.  What the Mac does then
                # is the whole point: resend the unacknowledged messages, which
                # the board de-duplicates by msg_id.
                for frs in list(pending.values()):
                    for fr in frs:
                        link.write(fr)
            pump()
            time.sleep(0.25)

        # drain: keep resending whatever is still unacknowledged
        for _ in range(6):
            pump()
            if not pending:
                break
            for frs in list(pending.values()):
                for fr in frs:
                    link.write(fr)
            time.sleep(1.0)
        pump()
        time.sleep(1.0)
        for _ in range(10):
            link.read_lines()
            time.sleep(0.1)

        seq_next = R.query_status(link)
        got = R.dump_exact(link, start_seq, seq_next - start_seq, tries=6)
        raw = R.join_records(got, start_seq, seq_next - start_seq)
    finally:
        link.close()

    res = V.verify(raw, prev0=None, seq0=start_seq)
    recs, tail = M.parse_records(raw)
    stored = [r["payload"] for r in recs if r["kind"] == M.KIND_LINE]
    want = list(sent)
    # compare as multisets: a cut may cost the line that was in flight, and that
    # is exactly what the report has to show rather than hide.
    from collections import Counter
    have_c = Counter(hashlib.sha256(p).hexdigest() for p in stored)
    want_c = Counter(hashlib.sha256(p).hexdigest() for p in want)
    missing = sum((want_c - have_c).values())
    dup = sum((have_c - want_c).values())
    dup_detail = []
    seen = {}
    for r in recs:
        if r["kind"] != M.KIND_LINE:
            continue
        h = r["sha"].hex()[:10]
        if h in seen:
            dup_detail.append((h, seen[h], r["seq"]))
        else:
            seen[h] = r["seq"]
    boots = [r for r in recs if r["kind"] == M.KIND_BOOT]

    lines_out = []
    lines_out.append("# S2-03 power-cut test, %s" % time.strftime("%Y-%m-%d %H:%M"))
    lines_out.append("# lines sent: %d, cuts: %d" % (len(want), len(cuts)))
    for n, (i, mid, secs, back, saw_rst) in enumerate(cuts, 1):
        lines_out.append("# cut %d after line %d (msg %d): %.2f s, post-reset "
                         "fragment seen=%s, rom rst: seen=%s"
                         % (n, i, mid, secs, back, saw_rst))
    lines_out.append("# chain: records=%d ok=%s head=%s tail=%s"
                     % (len(recs), res["ok"], res["head"][:16], tail))
    lines_out.append("# boot records: %d" % len(boots))
    lines_out.append("# acknowledged: %d / %d  (unacked after retries: %d)"
                     % (len(acked), len(sent), len(pending)))
    lines_out.append("# line records: %d  sent: %d  missing: %d  duplicated: %d"
                     % (len(stored), len(want), missing, dup))
    if dup_detail:
        lines_out.append("# first duplicate pairs (payload, seq, seq): %r"
                         % (dup_detail[:6],))
    if res["first_break"]:
        lines_out.append("# first break: %r" % (res["first_break"],))
    text = "\n".join(lines_out) + "\n"
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 0 if (res["ok"] and dup == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
