#!/usr/bin/env python3
"""Parse an ESP-IDF partition table binary (read_flash 0x8000 0xc00).

Usage: python3 parse_parttable.py <table.bin>
Prints one line per partition: name type subtype offset size(hex)
Exit 2 if the MD5 row / magic is not what we expect.
"""
import struct
import sys

MAGIC = 0x50AA  # little endian 0xAA50
TYPE_APP = 0x00
SUBT_NAMES = {0x00: "factory", 0x10: "ota_0"}


def parse(path):
    with open(path, "rb") as f:
        data = f.read()
    rows = []
    for i in range(95):  # 0xC00 = 95 entries + md5 row
        off = i * 32
        magic, ptype, subtype, offset, size = struct.unpack_from("<HBBII", data, off)
        if magic != MAGIC:
            break
        label = data[off + 12:off + 28].split(b"\0")[0].decode("ascii", "replace")
        rows.append(dict(index=i, label=label, type=ptype, subtype=subtype,
                         offset=offset, size=size))
    return rows


def main():
    rows = parse(sys.argv[1])
    if not rows:
        print("no partitions (bad magic)")
        return 2
    for r in rows:
        kind = "app" if r["type"] == TYPE_APP else "data"
        sub = SUBT_NAMES.get(r["subtype"], "0x%02x" % r["subtype"]) if r["type"] == 0 else "0x%02x" % r["subtype"]
        print("%-10s %-4s %-8s off=0x%06x size=0x%06x (%d)" %
              (r["label"], kind, sub, r["offset"], r["size"], r["size"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
