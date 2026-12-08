"""S2-09 rollback drill for one board.

    python3 s209_drill.py A

Steps (工单 §2, in this order): flash the new table (0x8000) + app (0x10000)
only; capture the boot log and require the MicroPython lane's banner; write the
whole backup back with --after no_reset; read the whole flash back *before any
boot* and compare sha256; reset, resync the judge index, and require the S2
behaviour (ASL ready=1 with the same index sha, one judgement identical to
S2-07, black-box seq never lower).
"""
import hashlib
import os
import re
import subprocess
import sys

sys.path.insert(0, "/tmp")
import s209_serial as ser  # noqa: E402

ESP = "~/.espressif/python_env/idf5.3_py3.15_env/bin/python3"
BENCH = os.path.expanduser("~/esp/mini-team/edge/bench")
BAK = os.path.expanduser("~/esp/backup/S2-09")
OUT = ("~/.cline/data/workspaces/chat/learning-loop/mini-team/"
       "Project Stage 2/3-可调试任务/实操测试数据")
RAW = ("~/.cline/data/workspaces/chat/learning-loop/mini-team/"
       "测试/raw/S2-09")
JUDGE = ("~/.cline/data/workspaces/chat/learning-loop/mini-team/"
         "Project Stage 2/1-答案盘判卷")
INDEX_SHA = "6612d42cd2ba7a9176af0ffcbae1986c29a0bcacdc5b3d8caa5989591bc03c4a"
S207_SHA = "06e9d52c1720fca412803e3b07c4b228ff113e303f4c7ab94665319d832bbfb7"

UNITS = {
    "A": dict(port="/dev/cu.usbmodem-A", size=0x800000,
              backup="unitA-orig.bin", bank="S2-04-bank", req0=7100),
    "B": dict(port="/dev/cu.usbmodem-B", size=0x1000000,
              backup="unitB-orig.bin", bank="S2-04-bank", req0=7200),
}

results = []


def note(tag, ok, detail):
    results.append((tag, ok, detail))
    print("%-26s %s  %s" % (tag, "PASS" if ok else "FAIL", detail), flush=True)


def esptool(u, log, *args):
    cmd = [ESP, "-m", "esptool", "--chip", "esp32s3", "-p", u["port"],
           "-b", "460800"] + [str(a) for a in args]
    with open(log, "a", encoding="utf-8") as f:
        f.write("\n$ " + " ".join(cmd) + "\n")
    cp = subprocess.run(cmd, capture_output=True)
    with open(log, "a", encoding="utf-8", errors="replace") as f:
        f.write(cp.stdout.decode("utf-8", "replace")[-6000:])
        f.write(cp.stderr.decode("utf-8", "replace")[-3000:])
    return cp.returncode


def capture(key, seconds):
    fd = ser.open_port(key)
    sink = {key: b""}
    try:
        ser.capture({key: fd}, seconds, sink)
    finally:
        os.close(fd)
    return sink[key].decode("utf-8", "replace").replace("\r\n", "\n")


def send_and_capture(line, seconds=8.0):
    fd = ser.open_port("C")
    sink = {"C": b""}
    try:
        ser.capture({"C": fd}, 1.0, sink)
        sink["C"] = b""
        os.write(fd, (line + "\n").encode())
        ser.capture({"C": fd}, seconds, sink)
    finally:
        os.close(fd)
    return sink["C"].decode("utf-8", "replace").replace("\r\n", "\n")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()



def main():
    unit = sys.argv[1]
    u = UNITS[unit]
    os.makedirs(RAW, exist_ok=True)
    log = os.path.join(OUT, "S2-09-drill-%s.log" % unit)
    open(log, "w").close()
    build = os.path.join(BENCH, "build-s2-mpy-%s" % unit)
    part = os.path.join(build, "partition_table", "partition-table.bin")
    app = os.path.join(build, "chaos_bench.bin")
    bak = os.path.join(BAK, u["backup"])
    back_sha = sha256_file(bak)

    print("=== drill %s  port %s  backup sha %s" % (unit, u["port"],
                                                   back_sha[:16]), flush=True)

    rc = esptool(u, log, "write_flash", "0x8000", part, "0x10000", app)
    note("%s flash-new" % unit, rc == 0, "exit %d (0x8000 + 0x10000 only)" % rc)

    boot1 = capture(unit, 20.0)
    with open(os.path.join(RAW, "S2-09-drill-%s-new-boot.log" % unit), "w",
              encoding="utf-8") as f:
        f.write(boot1)
    note("%s new-firmware-banner" % unit, "MPYBOOT|" in boot1,
         "MPYBOOT found" if "MPYBOOT|" in boot1 else "no MPYBOOT in 20 s")

    rc = esptool(u, log, "--after", "no_reset", "write_flash", "0x0", bak)
    note("%s rollback-write" % unit, rc == 0, "exit %d (--after no_reset)" % rc)

    verify = os.path.join(OUT, "S2-09-drill-%s-readback.bin" % unit)
    # --before no_reset: the chip is still in the stub from the write, and a
    # reset here would boot the restored app, which writes NVS/phy_init and
    # makes the sha differ for reasons that have nothing to do with the write
    # (S2-08 review gap 2).
    rc = esptool(u, log, "--before", "no_reset", "--after", "no_reset",
                 "read_flash", "0", u["size"], verify)
    got = sha256_file(verify) if os.path.exists(verify) else "-"
    note("%s rollback-sha" % unit, rc == 0 and got == back_sha,
         "%s vs %s" % (got[:16], back_sha[:16]))
    if got != back_sha:
        print("ROLLBACK FAILED for %s: stopping here" % unit, flush=True)
        return 1
    os.remove(verify)

    rc = esptool(u, log, "read_mac")
    note("%s reset" % unit, rc == 0, "exit %d" % rc)
    boot2 = capture(unit, 12.0)
    with open(os.path.join(RAW, "S2-09-drill-%s-rollback-boot.log" % unit), "w",
              encoding="utf-8") as f:
        f.write(boot2)
    note("%s rolled-back-boot" % unit, "chaos-run" in boot2,
         "old banner seen" if "chaos-run" in boot2 else "no chaos-run banner")

    sync = send_and_capture("ASY|0", 12.0)
    asl = send_and_capture("ASL|", 5.0)
    with open(os.path.join(RAW, "S2-09-drill-%s-sync.log" % unit), "w",
              encoding="utf-8") as f:
        f.write(sync + "\n" + asl)
    m = re.search(r"ASL\|%s\|1\|(\d+)\|([0-9a-f]{64})" % unit, asl)
    note("%s ASL-ready" % unit, bool(m) and m.group(2) == INDEX_SHA,
         m.group(0)[:60] if m else "no ASL line")

    jout = os.path.join(OUT, "S2-09-drill-%s-judge.jsonl" % unit)
    cp = subprocess.run(
        [sys.executable, os.path.join(JUDGE, "code", "s207_chain.py"),
         "--bank", os.path.join(JUDGE, "实操测试数据", u["bank"]),
         "--out", jout, "--req0", str(u["req0"]), "--limit", "1"],
        capture_output=True, text=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(cp.stdout[-3000:] + cp.stderr[-2000:])
    row = ""
    if os.path.exists(jout):
        with open(jout, "r", encoding="utf-8") as f:
            row = f.readline().strip()
    ok = ('"verdict": "PASS"' in row and S207_SHA in row)
    note("%s judge-matches-S2-07" % unit, ok, (row[:140] or "no row"))

    bbs = send_and_capture("BBQ|0|0", 6.0)
    m = re.search(r"BBS\|(\d+)", bbs)
    seq = int(m.group(1)) if m else -1
    note("%s bb-seq-continues" % unit, seq >= 10231,
         "BBS seq %d (dump ended at 10231)" % seq)

    print("\n--- %s drill summary ---" % unit)
    bad = [r for r in results if not r[1]]
    for tag, okk, detail in results:
        print("%-26s %s  %s" % (tag, "PASS" if okk else "FAIL", detail[:110]))
    print("RESULT: %s" % ("DRILL-PASS" if not bad else "DRILL-FAIL"))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
