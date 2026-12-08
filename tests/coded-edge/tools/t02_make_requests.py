#!/usr/bin/env python3
"""Build the T-02 acceptance requests + the expected answers (stdlib only).

Writes two files:
  --out-lines     requests, one per line, '@N ' prefix = wait N s before sending
  --out-expected  JSON list of {id, note, req, want:{...}|null}

The expected answers are computed here, in Python, from the definition in
测试/协议.md -- not read from the C module.  t02_verify.py then compares the
board's actual wire bytes against this file.
"""
import argparse
import json
import random

P = 65521


def crc16_ccitt(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def crc32_ieee(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
    return crc ^ 0xFFFFFFFF


def hex4(vals):
    return "".join("%04x" % v for v in vals)


def ok(vhex, flip=0):
    v = vhex
    if flip:
        v = vhex[:-1] + "%x" % (int(vhex[-1], 16) ^ 1)
    c = crc16_ccitt(vhex.encode())
    if flip == 2:
        c = crc16_ccitt(v.encode())
    return {"s": "ok", "v": v, "c": "%04x" % c}


def err(code):
    return {"s": "err", "c": code}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-lines", required=True)
    ap.add_argument("--out-expected", required=True)
    args = ap.parse_args()

    cases = []

    def add(req, want, note, gap=None):
        cases.append({"req": req, "want": want, "note": note, "gap": gap})

    # ---- 5 mv cases: random shards, all inside one 127 B line -----------
    rnd = random.Random(20261128)
    for k in range(5):
        for _ in range(200):
            w = rnd.randint(1, 4)
            n = rnd.randint(1, 6)
            rows = [[rnd.randrange(P) for _ in range(n)] for _ in range(w)]
            vec = [rnd.randrange(P) for _ in range(n)]
            req = ('{"t":"cc","i":%d,"o":"mv","r":%d,"w":%d,"n":%d,"M":"%s","v":"%s"}'
                   % (100 + k, k, w, n, hex4([x for r in rows for x in r]), hex4(vec)))
            if len(req) <= 127:
                break
        res = [sum(r[j] * vec[j] for j in range(n)) % P for r in rows]
        add(req, ok(hex4(res)), "mv case %d: %dx%d, shard %d" % (k, w, n, k))

    # ---- 5 crc cases: different payload lengths -------------------------
    for k, plen in enumerate([0, 1, 5, 12, 20]):
        payload = bytes(rnd.randrange(256) for _ in range(plen))
        req = ('{"t":"cc","i":%d,"o":"crc","r":%d,"v":"%s"}'
               % (200 + k, k, payload.hex()))
        add(req, ok("%08x" % crc32_ieee(payload)),
            "crc case %d: %d bytes" % (k, plen))

    # ---- capability and argument errors ---------------------------------
    add('{"t":"cc","i":301,"o":"fft","r":0,"v":"00"}', err("E_CAP_MISSING"),
        "unknown op must be refused, not guessed")
    add('{"t":"cc","i":302,"o":"mv","r":0,"w":2,"n":2,"M":"00010002","v":"00010002"}',
        err("E_BAD_ARG"), "short matrix must not be read past its end")
    add('{"t":"cc","i":303,"r":0,"v":"00"}', err("E_BAD_ARG"), "missing o")

    # ---- fault injection ------------------------------------------------
    add('{"t":"cc","i":401,"o":"mv","r":0,"w":1,"n":1,"M":"0002","v":"0003","f":1}',
        ok("0006", flip=1), "f=1: wrong value, checksum of the true value")
    add('{"t":"cc","i":402,"o":"mv","r":0,"w":1,"n":1,"M":"0002","v":"0003","f":2}',
        ok("0006", flip=2), "f=2: wrong value, checksum agrees with it (self-consistent lie)")
    add('{"t":"cc","i":403,"o":"mv","r":0,"w":1,"n":1,"M":"0002","v":"0003","f":0}',
        ok("0006"), "f=0: untouched control")
    add('{"t":"cc","i":404,"o":"crc","r":0,"v":"00112233","d":1}', None,
        "d=1: silence by design (no reply with this id)", gap=3.0)
    add('{"t":"cc","i":405,"o":"crc","r":0,"v":"00112233","y":1500}',
        ok("%08x" % crc32_ieee(bytes.fromhex("00112233"))),
        "y=1500: answer arrives ~1.5 s late", gap=4.5)

    # ---- regression of the old MVP paths --------------------------------
    add('{"kind":"task","task_type":"team_ping","from":"deepseek","to":"coordinator"}',
        {"s": "team_ping"}, "team_ping must still work")
    add('{"kind":"task","task_type":"edge_compute","from":"deepseek","to":"coordinator",'
        '"op":"poisson_cdf","n":3,"m":2.5}',
        {"s": "edge_compute_cap_missing"},
        "edge_compute no longer dresses TinyML up as the answer")

    # ---- the line limit: E_TOO_LONG, and nothing executed ---------------
    # First the boundary itself, so the cap is captured by evidence and not by
    # a constant: 254 B is carried whole and answered, 255 B is refused.
    def padded_mv(rid, length):
        head = ('{"t":"cc","i":%d,"o":"mv","r":0,"w":4,"n":1,'
                '"M":"bbe9e2a2c7bb186c","v":"fcf4"' % rid)
        mid = ',"pad":"'
        tail = '"}'
        return head + mid + "x" * (length - len(head) - len(mid) - len(tail)) + tail

    boundary = padded_mv(610, 254)
    assert len(boundary) == 254
    add(boundary, ok("57cd9a2c033600fd"), "254 B line: the longest one carried whole")
    over = padded_mv(611, 255)
    assert len(over) == 255
    add(over, {"s": "E_TOO_LONG"}, "255 B line: refused, never half-run")

    long_req = ('{"kind":"task","task_type":"team_ping","pad":"'
                + "x" * 300 + '","from":"deepseek","to":"coordinator"}')
    add(long_req, {"s": "E_TOO_LONG"},
        "329 B line: refused with E_TOO_LONG, no execution (%d B)" % len(long_req),
        gap=2.0)

    with open(args.out_lines, "w", encoding="utf-8") as f:
        for c in cases:
            if c["gap"] is not None:
                f.write("@%g %s\n" % (c["gap"], c["req"]))
            else:
                f.write(c["req"] + "\n")
    with open(args.out_expected, "w", encoding="utf-8") as f:
        json.dump(cases, f, indent=1)
    print("wrote %d requests" % len(cases))


if __name__ == "__main__":
    main()
