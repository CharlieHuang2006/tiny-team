#!/usr/bin/env python3
"""Host tests for edge/core/coded_op.c  (T-02).

The C module is compiled with the system `cc` (no IDF, no numpy) and driven
line by line; every answer is compared, byte for byte, against a Python
reference written here independently of the C code.

Wire contract (see 测试/协议.md):
  request    {"t":"cc","i":<id>,"o":"mv"|"crc","r":<shard>,...}
  reply ok   {"k":"r","i":<id>,"r":<shard>,"s":"ok","v":"<hex>","c":"<crc16hex>"}
  reply err  {"k":"r","i":<id>,"r":<shard>,"s":"err","e":{"c":"<CODE>"}}

Run: /usr/bin/python3 -m unittest discover -s 测试/coded_op -q
"""
import os
import random
import subprocess
import tempfile
import unittest

P = 65521
FW = os.environ.get("MINI_FW", "~/esp/mini-team")
CORE = os.path.join(FW, "edge", "core")
HERE = os.path.dirname(os.path.abspath(__file__))
HOST_BIN = os.path.join(tempfile.gettempdir(), "coded_op_host")


def crc16_ccitt(data: bytes) -> int:
    """CRC16-CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflect, no final xor)."""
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


def ref_mv(rows, n, vec):
    """rows: list of row lists (each len n); vec: list len n."""
    return [sum(r[k] * vec[k] for k in range(n)) % P for r in rows]


def ref_reply_ok(tid, shard, vhex, flip=0):
    if flip:
        # XOR the low bit of the last hex digit: '0'->'1', 'a'->'b', ...
        flipped = vhex[:-1] + "%x" % (int(vhex[-1], 16) ^ 1)
    else:
        flipped = vhex
    csum = crc16_ccitt(vhex.encode())          # checksum is always over the
    if flip == 2:                              # *unflipped* value unless f=2
        csum = crc16_ccitt(flipped.encode())
    return '{"k":"r","i":%d,"r":%d,"s":"ok","v":"%s","c":"%04x"}' % (
        tid, shard, flipped, csum)


def build():
    src = os.path.join(HERE, "coded_op_host.c")
    cp = subprocess.run(
        ["cc", "-std=c99", "-O2", "-Wall", "-Wextra", "-Werror",
         "-I", CORE, src, os.path.join(CORE, "coded_op.c"), "-o", HOST_BIN],
        capture_output=True, text=True)
    if cp.returncode != 0:
        raise AssertionError("cc failed:\n%s\n%s" % (cp.stdout, cp.stderr))


def run_line(line: str) -> str:
    cp = subprocess.run([HOST_BIN], input=line + "\n",
                        capture_output=True, text=True, timeout=20)
    if cp.returncode != 0:
        raise AssertionError("host rc=%d stderr=%s" % (cp.returncode, cp.stderr))
    return cp.stdout.strip()


class CodedOpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()

    # ---- mv -------------------------------------------------------------
    def test_mv_matches_reference_over_50_seeds(self):
        rnd = random.Random(20261128)
        for case in range(50):
            # Draw a shard that still fits one serial line; the envelope is
            # part of the contract, not an afterthought (see 协议.md §4).
            for _ in range(50):
                w = rnd.randint(1, 4)
                n = rnd.randint(1, 6)
                tid = case + 1
                shard = rnd.randint(0, 7)
                rows = [[rnd.randrange(P) for _ in range(n)] for _ in range(w)]
                vec = [rnd.randrange(P) for _ in range(n)]
                line = ('{"t":"cc","i":%d,"o":"mv","r":%d,"w":%d,"n":%d,"M":"%s","v":"%s"}'
                        % (tid, shard, w, n, hex4([x for r in rows for x in r]), hex4(vec)))
                if len(line) <= 127:
                    break
            else:
                self.fail("case %d: could not fit a shard in 127 B" % case)
            want = ref_reply_ok(tid, shard, hex4(ref_mv(rows, n, vec)))
            self.assertEqual(run_line(line), want, "case %d" % case)

    def test_mv_zero_and_boundary_values(self):
        # 0 and P-1 are the extremes of the ring; the mod must be exact there.
        rows = [[0, P - 1], [P - 1, P - 1]]
        vec = [P - 1, P - 1]
        line = ('{"t":"cc","i":9,"o":"mv","r":0,"w":2,"n":2,"M":"%s","v":"%s"}'
                % (hex4([x for r in rows for x in r]), hex4(vec)))
        want = ref_reply_ok(9, 0, hex4(ref_mv(rows, 2, vec)))
        self.assertEqual(run_line(line), want)

    def test_reply_carries_id_and_shard(self):
        line = '{"t":"cc","i":1234,"o":"mv","r":5,"w":1,"n":1,"M":"0002","v":"0003"}'
        out = run_line(line)
        self.assertIn('"i":1234', out)
        self.assertIn('"r":5', out)
        self.assertIn('"v":"0006"', out)

    # ---- crc ------------------------------------------------------------
    def test_crc_matches_reference_over_50_seeds(self):
        rnd = random.Random(424242)
        for case in range(50):
            blen = rnd.randint(0, 20)
            payload = bytes(rnd.randrange(256) for _ in range(blen))
            tid = 1000 + case
            line = ('{"t":"cc","i":%d,"o":"crc","r":%d,"v":"%s"}'
                    % (tid, case % 5, payload.hex()))
            want = ref_reply_ok(tid, case % 5, "%08x" % crc32_ieee(payload))
            self.assertEqual(run_line(line), want, "case %d (%d bytes)" % (case, blen))

    def test_crc_of_empty_payload_is_zero(self):
        line = '{"t":"cc","i":7,"o":"crc","r":0,"v":""}'
        self.assertEqual(run_line(line),
                         ref_reply_ok(7, 0, "%08x" % crc32_ieee(b"")))

    # ---- capabilities and arguments -------------------------------------
    def test_unknown_op_is_cap_missing(self):
        line = '{"t":"cc","i":3,"o":"fft","r":0,"v":"00"}'
        self.assertEqual(run_line(line),
                         '{"k":"r","i":3,"r":0,"s":"err","e":{"c":"E_CAP_MISSING"}}')

    def test_missing_op_is_bad_arg(self):
        line = '{"t":"cc","i":3,"r":0,"v":"00"}'
        self.assertEqual(run_line(line),
                         '{"k":"r","i":3,"r":0,"s":"err","e":{"c":"E_BAD_ARG"}}')

    def test_missing_id_is_bad_arg(self):
        line = '{"t":"cc","o":"crc","r":0,"v":"00"}'
        self.assertIn('"c":"E_BAD_ARG"', run_line(line))

    def test_mv_missing_vector_is_bad_arg(self):
        line = '{"t":"cc","i":1,"o":"mv","r":0,"w":1,"n":2,"M":"00010002"}'
        self.assertIn('"c":"E_BAD_ARG"', run_line(line))

    def test_mv_short_matrix_is_bad_arg(self):
        # w*n says four values, only two are present: must not be read past.
        line = '{"t":"cc","i":1,"o":"mv","r":0,"w":2,"n":2,"M":"00010002","v":"00010002"}'
        self.assertIn('"c":"E_BAD_ARG"', run_line(line))

    def test_mv_value_at_or_above_p_is_bad_arg(self):
        line = '{"t":"cc","i":1,"o":"mv","r":0,"w":1,"n":1,"M":"ffff","v":"0001"}'
        self.assertIn('"c":"E_BAD_ARG"', run_line(line))

    def test_odd_length_hex_is_bad_arg(self):
        line = '{"t":"cc","i":1,"o":"crc","r":0,"v":"abc"}'
        self.assertIn('"c":"E_BAD_ARG"', run_line(line))

    def test_non_hex_char_is_bad_arg(self):
        line = '{"t":"cc","i":1,"o":"crc","r":0,"v":"zz"}'
        self.assertIn('"c":"E_BAD_ARG"', run_line(line))

    # ---- checksum contract ----------------------------------------------
    def test_checksum_covers_the_hex_result_bytes(self):
        line = '{"t":"cc","i":1,"o":"mv","r":0,"w":1,"n":1,"M":"0002","v":"0003"}'
        out = run_line(line)
        vhex = out.split('"v":"')[1].split('"')[0]
        self.assertIn('"c":"%04x"' % crc16_ccitt(vhex.encode()), out)

    def test_key_order_does_not_matter(self):
        a = '{"t":"cc","i":5,"o":"mv","r":2,"w":1,"n":1,"M":"0004","v":"0005"}'
        b = '{"v":"0005","M":"0004","n":1,"w":1,"r":2,"o":"mv","i":5,"t":"cc"}'
        self.assertEqual(run_line(a), run_line(b))

    # ---- fault injection (flip) -----------------------------------------
    def test_flip_1_result_wrong_checksum_still_old(self):
        line = '{"t":"cc","i":1,"o":"mv","r":0,"w":1,"n":1,"M":"0002","v":"0003","f":1}'
        out = run_line(line)
        self.assertEqual(out, ref_reply_ok(1, 0, "0006", flip=1))
        self.assertNotIn('"v":"0006"', out)

    def test_flip_2_result_and_checksum_agree_on_the_wrong_value(self):
        line = '{"t":"cc","i":1,"o":"mv","r":0,"w":1,"n":1,"M":"0002","v":"0003","f":2}'
        out = run_line(line)
        self.assertEqual(out, ref_reply_ok(1, 0, "0006", flip=2))
        vhex = out.split('"v":"')[1].split('"')[0]
        self.assertIn('"c":"%04x"' % crc16_ccitt(vhex.encode()), out)

    def test_flip_0_is_untouched(self):
        line = '{"t":"cc","i":1,"o":"mv","r":0,"w":1,"n":1,"M":"0002","v":"0003","f":0}'
        self.assertEqual(run_line(line), ref_reply_ok(1, 0, "0006"))


if __name__ == "__main__":
    unittest.main()
