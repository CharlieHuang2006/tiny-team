"""Record UART to a file for hours -- and make the recorder prove it stayed awake.

Why the extra work.  The 2026-11-11 coupling run lost 48.6 % of its hour, and the
report could only say "host-side capture fell behind".  It had not fallen behind.
`pmset -g log` shows the host was on battery (9 %) and slept at 20:15:59, 20:20:40
and 20:38:55 -- the three holes, to the second.  An ESP32-S3 console on the
USB-Serial-JTAG path *drops* whatever it cannot write while the host is
suspended: the ring write times out and those bytes are gone, chip-side, with no
reset and no error line.  Both boards therefore lost the identical interval, and
the reader had nothing to read.  Reading in bigger chunks was never the fix.

So this tool does three things a `read(4096)` loop does not:

1. prevent   -- re-execs under `caffeinate -i -m` (plus `-s` on AC power), and
               refuses any run over 10 min while on battery;
2. detect    -- every second it compares wall-clock delta against monotonic
               delta; a host suspend shows up as wall >> mono, not as a silence
               that has to be interpreted later;
3. attribute -- writes a sidecar `<out>.rec` with a heartbeat, a byte count and
               the largest data gap.  A hole in the data with heartbeats beside
               it is not the reader's fault, and the sidecar is what proves it.

1 and 2 are cheap; 3 is the one that would have saved the last report paragraph.

One thing to know before using it: **on macOS, attaching to the port resets the
chip once.**  The CDC driver raises DTR/RTS when the port is opened, and RTS is
wired to EN on this board.  It is not this script's doing -- pyserial's
`_reconfigure_port()` never touches the modem lines, so there is no software way
to attach without that reset.  The rts/dtr assignment before open() is kept
because it is free and does help on some other platforms.

Practical consequence for a long campaign: attach the recorder **once**, then
leave it attached.  A reconnect (cable blip, port taken by something else) costs
a reset and one `resuming run N` line in the log -- visible in the record, not
silent.

usage: serlog.py PORT SECONDS OUT.log [--no-caffeinate] [--allow-battery]
"""
import os
import shutil
import subprocess
import sys
import time

PING_S = 1.0        # sidecar heartbeat period
GAP_S = 2.0         # a read gap longer than this is written into the sidecar
SUSPEND_S = 0.5     # wall-minus-monotonic above this is a host suspend
CHUNK = 16384
READ_TIMEOUT = 0.2


# ------------------------------------------------------------------ host state
def batt_status(text):
    """(on_ac, remaining_s) from `pmset -g batt` text."""
    on_ac = "AC Power" in text
    for line in text.splitlines():
        if "remaining" not in line:
            continue
        for tok in line.split():
            if tok.count(":") == 1 and tok.replace(":", "").isdigit():
                h, m = tok.split(":")
                return on_ac, int(h) * 3600 + int(m) * 60
    return on_ac, None


def pmset(*args):
    try:
        return subprocess.run(("pmset",) + args, capture_output=True, text=True,
                              timeout=5).stdout
    except Exception:
        return ""


def classify(dt_wall, dt_mono):
    """Turn one loop iteration into what happened to the host.

    dt_wall is the time.time() delta, dt_mono the time.monotonic() delta.
    CLOCK_REALTIME keeps counting through a suspend, CLOCK_MONOTONIC does not, so
    their difference *is* the suspend duration.  Shared by the loop and the tests.
    """
    suspend = dt_wall - dt_mono
    if suspend > SUSPEND_S:
        return "suspend", suspend
    if dt_mono > GAP_S:
        return "silent", dt_mono
    return "ok", dt_mono


def maybe_caffeinate(argv):
    """Re-exec under caffeinate so an idle host cannot sleep through the run."""
    if os.environ.get("SERLOG_CAFFEINATED"):
        return True, ""
    exe = shutil.which("caffeinate")
    if not exe:
        return False, "caffeinate not found -- a host suspend would cost data"
    flags = ["-i", "-m"]
    if batt_status(pmset("-g", "batt"))[0]:
        flags.append("-s")
    os.environ["SERLOG_CAFFEINATED"] = "1"
    # argv must already start with the interpreter, e.g. [python, serlog.py, ...]
    os.execv(exe, [exe] + flags + list(argv))
    return True, ""        # not reached


# ------------------------------------------------------------------------ port
def open_port(port):
    import serial          # here, not at module level, so the tests can import us
    s = serial.Serial()
    s.port = port
    s.baudrate = 115200
    s.timeout = READ_TIMEOUT
    # Both must be assigned before open(): pyserial applies them during open(),
    # and any window with RTS high holds EN low and resets the chip.
    s.rts = False
    s.dtr = False
    s.open()
    return s



def run(port, secs, out, ping=PING_S, say=print):
    """Read `port` for `secs` into `out`; write the liveness sidecar `out + '.rec'`.

    Returns a dict of the counters so the tests can assert on them without
    scraping the sidecar.
    """
    t0_mono, t0_wall = time.monotonic(), time.time()
    last_mono, last_wall = t0_mono, t0_wall
    last_data = t0_mono
    last_ping = t0_mono
    total = reads = reopens = 0
    suspend_total = 0.0
    max_data_age = 0.0
    gaps_reported = 0
    thresholds = [5, 10, 20, 40, 80, 160, 320, 640, 1280, 2560]
    s = None

    with open(out, "ab", buffering=0) as f, open(out + ".rec", "w") as rec:
        rec.write("# serlog sidecar -- host heartbeat. A hole in the data that has\n"
                  "# heartbeats beside it was not the reader's fault.\n")
        rec.write("# out=%s port=%s asked_s=%.0f\n" % (out, port, secs))
        while time.monotonic() - t0_mono < secs:
            if s is None:
                try:
                    s = open_port(port)
                    reopens += 1
                    f.write(("\n===== recorder attached at t+%.0fs =====\n"
                             % (time.monotonic() - t0_mono)).encode())
                except Exception as e:
                    rec.write("# reopen failed: %s\n" % e)
                    rec.flush()
                    time.sleep(1)
                    continue

            try:
                d = s.read(CHUNK)
            except Exception:
                # Cable pulled or the port was taken: drop it and try again.
                try:
                    s.close()
                except Exception:
                    pass
                s = None
                continue

            now_mono, now_wall = time.monotonic(), time.time()
            kind, val = classify(now_wall - last_wall, now_mono - last_mono)
            if kind == "suspend":
                suspend_total += val
                rec.write("# HOST SUSPEND %.1fs -- prints emitted during it are LOST\n"
                          "#   (USB-Serial-JTAG drops writes the host is not draining)\n"
                          % val)
                say("!! host suspended for %.1f s -- that window is gone" % val)
            last_mono, last_wall = now_mono, now_wall

            if d:
                f.write(d)
                total += len(d)
                reads += 1
                last_data = now_mono

            age = now_mono - last_data
            max_data_age = max(max_data_age, age)
            while gaps_reported < len(thresholds) and age >= thresholds[gaps_reported]:
                rec.write("# GAP data_age=%.1fs reader_alive=1 bytes=%d (no data from "
                          "the board; the recorder was reading)\n"
                          % (age, total))
                gaps_reported += 1

            if now_mono - last_ping >= ping:
                last_ping = now_mono
                rec.write("t=%.1f wall=%.0f bytes=%d reads=%d data_age=%.1f "
                          "suspend_s=%.1f\n"
                          % (now_mono - t0_mono, now_wall, total, reads, age,
                             suspend_total))
                rec.flush()

        if s is not None:
            try:
                s.close()
            except Exception:
                pass
        elapsed = time.monotonic() - t0_mono
        rec.write("# SUMMARY elapsed_s=%.1f bytes=%d reads=%d reopens=%d "
                  "suspend_s=%.1f max_data_age_s=%.1f\n"
                  % (elapsed, total, reads, reopens, suspend_total, max_data_age))
        rec.flush()

    return {"elapsed": elapsed, "bytes": total, "reads": reads, "reopens": reopens,
            "suspend": suspend_total, "max_data_age": max_data_age}


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("--")]
    flags = [a for a in argv[1:] if a.startswith("--")]
    if len(args) != 3:
        sys.exit(__doc__.strip().splitlines()[-1])
    port, secs, out = args[0], float(args[1]), args[2]

    on_ac, rem = batt_status(pmset("-g", "batt"))
    sleep_min = ""
    for line in pmset("-g").splitlines():
        if line.split()[:1] == ["sleep"]:
            sleep_min = line.split()[1]

    if "--no-caffeinate" not in flags:
        ok, why = maybe_caffeinate([sys.executable] + list(argv))
        if not ok:
            print("warning:", why)

    if not on_ac and "--allow-battery" not in flags and secs > 600:
        sys.exit("refusing: %.0f s on battery. A host that drains, hibernates or "
                 "idles to sleep costs board-side data that cannot be recovered "
                 "(2026-11-11: three holes, 48.6 % of the hour). Plug in, or pass "
                 "--allow-battery." % secs)
    if not on_ac:
        print("warning: on battery -- pmset says %d:%02d left; runs over 10 min are "
              "refused unless --allow-battery" % divmod(rem or 0, 3600))
    if sleep_min == "0":
        print("note: host sleep is disabled (pmset sleep 0)")

    print("recording %s for %.0f s -> %s (+ .rec sidecar)" % (port, secs, out))
    r = run(port, secs, out)
    print("done: %.1f s, %d bytes, %d reads, %d attach(es), host suspend %.1f s, "
          "longest data hole %.1f s"
          % (r["elapsed"], r["bytes"], r["reads"], r["reopens"], r["suspend"],
             r["max_data_age"]))
    if r["suspend"] > 0:
        print("!! this run has a host-suspend hole -- do not call it continuous")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
