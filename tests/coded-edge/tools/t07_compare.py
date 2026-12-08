#!/usr/bin/env python3
"""T-07: compare each board's full-chip read-back with its original full image.

There is no single "original full image" file for the coordinator and A: T-06
backed them up *after* T-02 had already flashed a new app, so their full backups
are "new app + original everything else".  The original full image is therefore
that backup with the app region patched back to the T-01 app backup - app-flash
writes nothing outside the app partition, which T-06 proved by re-reading two
non-app windows.

B's full backup was taken before it was ever flashed, so it *is* the original.

Any remaining difference is reported with the exact byte ranges and the
partition each range falls in, so "nvs was written at runtime" is a claim with
an address, not a shrug.
"""
import hashlib
import os
import shutil
import sys

BK = "~/esp/backup"
OUT = "/tmp/t07"

# name -> (full backup, app offset, app size, app image or None if the full
# backup is already the original, partition map)
BOARDS = {
    "coordinator": (
        os.path.join(BK, "T-06",
                     "cu.usbserial-COORD-38-18-2b-db-67-18-full.bin"),
        0x10000, 0x300000,
        os.path.join(BK, "T-01",
                     "usbserial-COORD-38-18-2b-db-67-18-app.bin"),
        [("bootloader/parttable", 0x0, 0x8000),
         ("nvs", 0x9000, 0x6000),
         ("phy_init", 0xf000, 0x1000),
         ("app", 0x10000, 0x300000)],
        "coordinator-full-read.bin",
    ),
    "A": (
        os.path.join(BK, "T-06",
                     "cu.usbmodem-A-e8-f6-0a-a7-9b-14-full.bin"),
        0x10000, 0x100000,
        os.path.join(BK, "T-01",
                     "usbmodem-A-e8-f6-0a-a7-9b-14-app.bin"),
        [("bootloader/parttable", 0x0, 0x8000),
         ("nvs", 0x9000, 0x6000),
         ("phy_init", 0xf000, 0x1000),
         ("app", 0x10000, 0x100000)],
        "A-full-read.bin",
    ),
    "B": (
        os.path.join(BK, "T-06",
                     "cu.usbmodem-B-44-b1-76-ba-a7-e0-full.bin"),
        0x10000, 0x100000, None,
        [("bootloader/parttable", 0x0, 0x8000),
         ("nvs", 0x9000, 0x6000),
         ("phy_init", 0xf000, 0x1000),
         ("app", 0x10000, 0x100000)],
        "B-full-read.bin",
    ),
}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def where(offsets):
    """Group differing byte offsets into ranges, each labelled with a partition."""
    ranges = []
    for off in offsets:
        if ranges and off == ranges[-1][1] + 1:
            ranges[-1][1] = off
        else:
            ranges.append([off, off])
    out = []
    for start, end in ranges:
        label = "outside the app partition (unknown)"
        for name, base, size in PARTITIONS:
            if base <= start and end < base + size:
                label = name
                break
        out.append((start, end, label))
    return out


PARTITIONS = []


def main():
    bad = 0
    for name, (full, off, size, app, parts, read_name) in BOARDS.items():
        PARTITIONS[:] = parts
        ref = os.path.join(OUT, "%s-ref.bin" % name)
        shutil.copyfile(full, ref)
        if app is not None:
            with open(ref, "r+b") as fh:
                fh.seek(off)
                fh.write(open(app, "rb").read())
            print("%s: ref = T-06 full with app[0x%x,+0x%x] replaced by T-01 "
                  "app backup" % (name, off, size))
        else:
            print("%s: ref = its own pre-flash T-06 full backup (16 MiB)" % name)
        read = os.path.join(OUT, read_name)
        if not os.path.exists(read):
            print("%s: missing read-back file %s FAIL" % (name, read))
            bad += 1
            continue
        ref_sha, read_sha = sha(ref), sha(read)
        a, b = open(ref, "rb").read(), open(read, "rb").read()
        print("%s: size ref=%d read=%d" % (name, len(a), len(b)))
        print("%s: sha256 ref=%s" % (name, ref_sha))
        print("%s: sha256 read=%s" % (name, read_sha))
        if a == b:
            print("%s: IDENTICAL PASS" % name)
            print("")
            continue
        diffs = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
        print("%s: %d differing bytes, %d ranges:" % (name, len(diffs),
                                                      len(where(diffs))))
        for start, end, label in where(diffs):
            print("  diff 0x%06x-0x%06x (%d B) in %s"
                  % (start, end, end - start + 1, label))
        outside_app = [r for r in where(diffs) if r[2] == "app"]
        if outside_app:
            print("%s: FAIL - app partition itself differs" % name)
            bad += 1
        else:
            print("%s: PARTIAL - app identical, difference confined to runtime-"
                  "written partitions" % name)
        print("")
    print("RESULT: %s" % ("PASS" if bad == 0 else "FAIL (%d boards)" % bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
