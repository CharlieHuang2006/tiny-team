#!/usr/bin/env python3
"""T-07: compact summary of what differs between ref and read-back images.

tools/t07_compare.py prints every differing byte range (hundreds of lines for a
nvs that was written at runtime). This script prints the same conclusion in a
form a human can check: per-partition sha256, and for nvs the per-4KiB-page
state/seq numbers and differing-byte counts.

nvs page header (ESP-IDF): uint32 state, uint32 seq, uint32 version,
uint32 unused, uint32 crc, uint8 reserved[12].
"""
import hashlib
import os
import struct
import sys

OUT = "/tmp/t07"
PARTS = [("bootloader+parttable", 0x0, 0x8000),
         ("nvs", 0x9000, 0x6000),
         ("phy_init", 0xf000, 0x1000),
         ("app", 0x10000, 0x100000)]  # app size trimmed per board below
BOARDS = {"coordinator": 0x300000, "A": 0x100000, "B": 0x100000}


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def main():
    for name, app_size in BOARDS.items():
        ref = open(os.path.join(OUT, "%s-ref.bin" % name), "rb").read()
        read = open(os.path.join(OUT, "%s-full-read.bin" % name), "rb").read()
        print("== %s  size ref=%d read=%d" % (name, len(ref), len(read)))
        for label, base, size in PARTS:
            if label == "app":
                size = app_size
            a, b = ref[base:base + size], read[base:base + size]
            same = "IDENTICAL" if a == b else "DIFFERS"
            print("   %-20s 0x%06x+0x%06x  %s  ref=%s read=%s"
                  % (label, base, size, same, sha(a)[:16], sha(b)[:16]))
        print("   nvs pages (4 KiB each):")
        for pg in range(0x9000, 0xf000, 4096):
            ha, hb = ref[pg:pg + 32], read[pg:pg + 32]
            sa, qa = struct.unpack("<II", ha[0:8])
            sb, qb = struct.unpack("<II", hb[0:8])
            nb = sum(1 for i in range(pg, pg + 4096) if ref[i] != read[i])
            idx = [i for i in range(pg, pg + 4096) if ref[i] != read[i]]
            span = ("0x%06x-0x%06x" % (idx[0], idx[-1])) if idx else "-"
            print("     0x%05x state 0x%08x->0x%08x seq %d->%d "
                  "diff_bytes=%-5d span=%s"
                  % (pg, sa, sb, qa, qb, nb, span))
        total = sum(1 for i in range(min(len(ref), len(read)))
                    if ref[i] != read[i])
        outside = [i for i in range(min(len(ref), len(read)))
                   if ref[i] != read[i] and not (0x9000 <= i < 0xf000)]
        print("   total differing bytes=%d, outside nvs=%d"
              % (total, len(outside)))
        print("")
    return 0


if __name__ == "__main__":
    sys.exit(main())
