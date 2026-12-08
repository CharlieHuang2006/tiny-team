"""Generate the test vectors in this directory.

A vector is one file:

    {"name": ..., "note": ..., "events": [...], "records": N, "sha256": "<hex>"}

``events`` is the model's input (see bb_model.Board); ``sha256`` is the digest
of the card image the model produces for it.

Where the expected digest comes from -- honestly: from the model, once.  A
vector cannot prove the model right, so the format is anchored elsewhere by
``tests/test_handbuilt.py``, which rebuilds a record from the written spec with
nothing but ``struct``/``zlib`` and compares.  The vectors' job is different and
still worth doing: they freeze *behaviour* (fragmentation, lost fragments, boot
counters, byte-odd payloads) so a later change cannot quietly move it.

    python3 vectors/gen_vectors.py            # rewrite ./*.json
    python3 vectors/gen_vectors.py --check    # exit 1 if any file disagrees
"""
import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import bb_model as M  # noqa: E402


def frames(msg_id, payload, t_host=1700000000000, src=M.SRC_HEARTBEAT,
           kind=M.KIND_LINE):
    return [f.decode("ascii") for f in
            M.frames_for_payload(msg_id, t_host, src, kind, payload)]


def ev(at, payload, msg_id, **kw):
    return [dict(at=at, frame=f) for f in frames(msg_id, payload, **kw)]


def cases():
    c = []

    c.append(dict(
        name="01-single-short-line",
        note="one heartbeat line, one frame, one record",
        events=ev(1000, "[2026-11-29 01:30][Atlas][x][\u8fdb\u884c]".encode("utf-8"), 1),
    ))
    c.append(dict(
        name="02-exactly-128-bytes",
        note="chunk boundary: 128 B is still one frame",
        events=ev(1100, b"A" * 128, 2),
    ))
    c.append(dict(
        name="03-129-bytes-two-fragments",
        note="one byte past the chunk -> two fragments, one record",
        events=ev(1200, b"B" * 129, 3),
    ))
    c.append(dict(
        name="04-300-bytes-three-fragments",
        note="300 B = 128 + 128 + 44",
        events=ev(1300, bytes(range(256)) + b"C" * 44, 4),
    ))
    c.append(dict(
        name="05-empty-payload",
        note="an empty line still gets one frame and one record",
        events=ev(1400, b"", 5),
    ))
    c.append(dict(
        name="06-non-utf8-bytes",
        note="payload is bytes: 0x80 0xff 0x00 are preserved",
        events=ev(1500, b"\x80\xff\x00\xfe", 6),
    ))
    c.append(dict(
        name="07-utf8-chinese",
        note="multi-byte UTF-8 inside a heartbeat-shaped line",
        events=ev(1600, "[2026-11-29][Atlas][\u5f00\u5de5][\u8fdb\u884c]".encode("utf-8"), 7),
    ))
    c.append(dict(
        name="08-oversize-600-bytes",
        note="a 600 B line needs five frames and is still one record",
        events=ev(1700, b"D" * 600, 8),
    ))
    c.append(dict(
        name="09-exact-multiple-256",
        note="two chunks exactly",
        events=ev(1800, b"E" * 256, 9),
    ))
    c.append(dict(
        name="10-1024-bytes",
        note="eight fragments",
        events=ev(1900, b"F" * 1024, 10),
    ))
    c.append(dict(
        name="11-frag-lost-then-next-message",
        note="1 of 3 fragments, then a different msg_id: a sys/frag_lost record",
        events=(ev(2000, b"G" * 300, 11)[:1] + ev(2100, b"next", 12)),
    ))
    c.append(dict(
        name="12-frag-lost-at-end",
        note="incomplete message when the stream stops",
        events=ev(2200, b"H" * 300, 13)[:2],
    ))
    c.append(dict(
        name="13-out-of-order-fragments",
        note="fragment 1 before fragment 0 still reassembles; stamped at completion",
        events=[dict(at=2300, frame=f)
                for f in list(reversed(frames(14, b"I" * 300)))],
    ))
    c.append(dict(
        name="14-boot-count-change",
        note="boot 3 then boot 4; the records carry the counter",
        events=[dict(at=0, boot=3)] + ev(100, b"b3", 15) +
               [dict(at=5000, boot=4)] + ev(5100, b"b4", 16),
    ))
    c.append(dict(
        name="15-no-boot-event",
        note="boot count stays 0 when the stream never says otherwise",
        events=ev(3000, b"J", 17),
    ))
    c.append(dict(
        name="16-twenty-lines",
        note="sequence and chain across twenty records",
        events=[e for i in range(20)
                for e in ev(100 * i, b"line %02d" % i, 100 + i)],
    ))
    c.append(dict(
        name="17-mixed-sources",
        note="heartbeat / minitask / minireply keep their source byte",
        events=(ev(4000, b"hb", 18, src=M.SRC_HEARTBEAT) +
                ev(4010, b"task", 19, src=M.SRC_MINITASK) +
                ev(4020, b"reply", 20, src=M.SRC_MINIREPLY)),
    ))
    c.append(dict(
        name="18-long-t-host",
        note="t_host beyond 2^32 ms (year 2100+) is not truncated",
        events=ev(4300, b"K", 21, t_host=4102444800000),
    ))
    c.append(dict(
        name="19-large-msg-id",
        note="msg_id at the 32-bit ceiling",
        events=ev(4400, b"L", 0xFFFFFFFF),
    ))
    c.append(dict(
        name="20-two-lost-messages",
        note="two half messages are flushed in the order they started",
        events=(ev(4500, b"M" * 300, 22)[:1] + ev(4600, b"N" * 300, 23)[:1] +
                ev(4700, b"done", 24)),
    ))
    c.append(dict(
        name="21-longest-single-frame",
        note="the longest payload a single frame can carry",
        events=ev(4800, b"O" * 128, 25),
    ))
    c.append(dict(
        name="22-empty-then-normal",
        note="an empty record followed by a normal one",
        events=ev(4900, b"", 26) + ev(4910, b"P", 27),
    ))
    return c


def emit(case):
    img = M.run_events(case["events"])
    recs, tail = M.parse_records(img)
    assert tail is None, tail
    return dict(name=case["name"], note=case["note"], events=case["events"],
                records=len(recs), sha256=hashlib.sha256(img).hexdigest())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)

    bad = 0
    made = 0
    for case in cases():
        path = os.path.join(HERE, case["name"] + ".json")
        body = json.dumps(emit(case), indent=1, ensure_ascii=False) + "\n"
        if args.check:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    old = f.read()
            except FileNotFoundError:
                old = ""
            if old != body:
                print("MISMATCH %s" % path)
                bad += 1
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
        made += 1
    print("%s %d vectors" % ("checked" if args.check else "wrote", made))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())

