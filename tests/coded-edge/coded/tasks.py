"""What gets split and checked: task generation, shard requests, line budget.

Every request here is a line the coordinator understands (`测试/协议.md`), and
every expected answer is computed on the Mac from the definition - never read
back from the firmware.
"""
import random

import codec

P = codec.P
LINE_MAX = 254          # 254 B carried, 255 B refused (协议.md, T-02 long3)
MAX_CELLS = 64          # coded_op: w * n <= 64


def hex4(values):
    return "".join("%04x" % v for v in values)


def _extras(to_local, inject):
    """Optional tail keys: local routing and the test-only fault injection the
    protocol defines (`f` flip, `d` silence, `y` straggler delay)."""
    out = ''
    if to_local:
        out += ',"to":"coordinator"'
    for key, val in sorted((inject or {}).items()):
        if key not in ("f", "d", "y"):
            raise ValueError("unknown injection %r" % (key,))
        out += ',"%s":%d' % (key, int(val))
    return out


def mv_request(task_id, shard, rows, vec, to_local=False, inject=None):
    req = ('{"t":"cc","i":%d,"o":"mv","r":%d,"w":%d,"n":%d,"M":"%s","v":"%s"}'
           % (task_id, shard, len(rows), len(vec), hex4([v for r in rows for v in r]),
              hex4(vec)))
    return req[:-1] + _extras(to_local, inject) + '}'


def crc_request(task_id, shard, payload, to_local=False, inject=None):
    req = ('{"t":"cc","i":%d,"o":"crc","r":%d,"v":"%s"}'
           % (task_id, shard, payload.hex()))
    return req[:-1] + _extras(to_local, inject) + '}'


def line_bytes(w, vec_len, task_id=999999, shard=63, to_local=False):
    """Length of a worst-case mv shard line: base text + 4 hex per matrix cell
    + 4 hex per vector cell."""
    rows = [[P - 1] * vec_len for _ in range(w)]
    return len(mv_request(task_id, shard, rows, [P - 1] * vec_len, to_local))


def max_block_rows(vec_len, task_id=999999, shard=63, to_local=False):
    """Largest w that both the firmware (w*n <= 64) and the line cap allow."""
    best = 0
    for w in range(1, MAX_CELLS + 1):
        if w * vec_len > MAX_CELLS:
            break
        if line_bytes(w, vec_len, task_id, shard, to_local) > LINE_MAX:
            break
        best = w
    return best


def crc32_ieee(payload):
    crc = 0xFFFFFFFF
    for b in payload:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
        crc &= 0xFFFFFFFF
    return crc ^ 0xFFFFFFFF


def make_mv(seed, vec_len, k, block_rows):
    """k blocks of block_rows rows, one shared vector; the answer is A*x mod P."""
    rnd = random.Random(seed)
    total = k * block_rows
    A = [[rnd.randrange(P) for _ in range(vec_len)] for _ in range(total)]
    x = [rnd.randrange(P) for _ in range(vec_len)]
    blocks = [A[b * block_rows:(b + 1) * block_rows] for b in range(k)]
    return {
        "kind": "mv",
        "seed": seed,
        "vec_len": vec_len,
        "k": k,
        "block_rows": block_rows,
        "blocks": blocks,
        "x": x,
        "want": codec.dot_rows(A, x),
    }


def make_crc(seed, length):
    rnd = random.Random(seed)
    payload = bytes(rnd.randrange(256) for _ in range(length))
    return {
        "kind": "crc",
        "seed": seed,
        "payload": payload,
        "want": "%08x" % crc32_ieee(payload),
    }


def check_mv(decoded_blocks, task):
    """Bit-exact check of a decoded answer against the Mac reference."""
    got = codec.assemble(decoded_blocks)
    return {
        "ok": got == task["want"],
        "got": got,
        "want": task["want"],
        "first_diff": next((i for i, (a, b) in enumerate(zip(got, task["want"])) if a != b), None),
    }


def check_crc(got_hex, task):
    return {"ok": got_hex == task["want"], "got": got_hex, "want": task["want"],
            "first_diff": None if got_hex == task["want"] else 0}
