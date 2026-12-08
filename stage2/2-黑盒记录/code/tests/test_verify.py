"""The verifier has to name the right damage -- that is the whole product."""
import base64
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bb_model as M      # noqa: E402
import bb_verify as V     # noqa: E402


def clean_image(nlines=6, boot=1):
    b = M.Board()
    if boot:
        b.boot_event(0, boot)
    for i in range(nlines):
        for f in M.frames_for_payload(100 + i, 1700000000000 + i, M.SRC_HEARTBEAT,
                                      M.KIND_LINE, b"line number %d" % i):
            b.frame(10 + i, f)
    return bytes(b.out)


def shadow_of(img):
    recs, _ = M.parse_records(img)
    return [dict(src=r["src"], kind=r["kind"], t_host=r["t_host_ms"],
                 sha256=r["sha"].hex())
            for r in recs if r["kind"] == M.KIND_LINE]


class Clean(unittest.TestCase):
    def test_clean_image_verifies(self):
        res = V.verify(clean_image())
        self.assertTrue(res["ok"], res["first_break"])
        self.assertEqual(res["n"], 7)            # 1 boot + 6 lines
        self.assertIsNone(res["first_break"])

    def test_dump_round_trip(self):
        img = clean_image()
        recs, _ = M.parse_records(img)
        with tempfile.NamedTemporaryFile("w", suffix=".dump", delete=False) as f:
            for r in recs:
                f.write("BBD|%d|0|1|%s\n" % (r["seq"],
                                            base64.b64encode(r["raw"]).decode()))
            path = f.name
        try:
            self.assertEqual(V.load_dump(path), img)
            self.assertTrue(V.verify(V.load_dump(path))["ok"])
        finally:
            os.unlink(path)


class Damage(unittest.TestCase):
    def test_tampered_payload_is_named(self):
        img = bytearray(clean_image())
        recs, _ = M.parse_records(bytes(img))
        target = recs[3]
        img[target["off"] + M.HEADER_LEN + 2] ^= 0x40
        res = V.verify(bytes(img))
        self.assertFalse(res["ok"])
        self.assertEqual(res["first_break"]["type"], "tamper")
        self.assertEqual(res["first_break"]["seq"], target["seq"])

    def test_plausible_edit_with_fixed_crc_is_caught_by_the_chain(self):
        """The interesting tamper: content changed AND crc recomputed."""
        img = bytearray(clean_image())
        recs, _ = M.parse_records(bytes(img))
        t = recs[3]
        new_payload = b"edited line!!"
        off = t["off"]
        img[off + M.O_PLEN:off + M.O_PLEN + 4] = struct.pack("<I", len(new_payload))
        img[off + M.O_SHA:off + M.O_SHA + 32] = M.payload_sha(new_payload)
        img[off + M.HEADER_LEN:off + M.HEADER_LEN + t["payload_len"]] = new_payload
        body = bytes(img[off:off + M.O_CRC]) + new_payload
        struct.pack_into("<I", img, off + M.O_CRC, M.crc32(body))
        res = V.verify(bytes(img))
        self.assertFalse(res["ok"])
        self.assertEqual((res["first_break"]["type"], res["first_break"]["seq"]),
                         ("tamper", t["seq"]))
        self.assertIn("rec_hash", res["first_break"]["detail"])

    def test_deleted_record_is_named_as_deleted(self):
        img = clean_image()
        recs, _ = M.parse_records(img)
        t = recs[3]
        damaged = img[:t["off"]] + img[t["off"] + len(t["raw"]):]
        res = V.verify(damaged)
        self.assertFalse(res["ok"])
        self.assertEqual(res["first_break"]["type"], "deleted")
        self.assertEqual(res["first_break"]["seq"], t["seq"])

    def test_swapped_records_are_named_as_reordered(self):
        img = clean_image()
        recs, _ = M.parse_records(img)
        a, b = recs[3], recs[4]
        damaged = (img[:a["off"]] + b["raw"] + a["raw"] +
                   img[b["off"] + len(b["raw"]):])
        res = V.verify(damaged)
        self.assertFalse(res["ok"])
        self.assertEqual(res["first_break"]["type"], "reordered")

    def test_half_written_tail_is_torn_not_tampered(self):
        img = clean_image()
        recs, _ = M.parse_records(img)
        last = recs[-1]
        damaged = img[:last["off"] + M.HEADER_LEN + 3]     # header + 3 bytes
        res = V.verify(damaged)
        self.assertFalse(res["ok"])
        self.assertEqual(res["first_break"]["type"], "torn_tail")
        self.assertEqual(res["n"], len(recs) - 1)

    def test_garbage_after_the_last_record_is_tamper(self):
        # 200 zero bytes: long enough for a header, so it is not a torn write
        # of one record -- it is a block that was never a record.
        img = clean_image() + b"\x00" * 200
        res = V.verify(img)
        self.assertFalse(res["ok"])
        self.assertEqual(res["first_break"]["type"], "tamper")
        self.assertIn("bad_magic", res["first_break"]["detail"])

    def test_short_garbage_tail_is_torn(self):
        # Fewer bytes than a header is exactly what a power cut mid-header
        # leaves behind; calling that tampering would hide the normal failure.
        img = clean_image() + b"\x00" * 32
        res = V.verify(img)
        self.assertEqual(res["first_break"]["type"], "torn_tail")
        self.assertEqual(res["n"], 7)



class Shadow(unittest.TestCase):
    def test_matching_shadow_is_clean(self):
        img = clean_image()
        self.assertTrue(V.verify(img, shadow=shadow_of(img))["ok"])

    def test_shadow_disagreement_is_named(self):
        img = clean_image()
        sh = shadow_of(img)
        sh[2]["sha256"] = "00" * 32
        res = V.verify(img, shadow=sh)
        self.assertFalse(res["ok"])
        self.assertEqual(res["first_break"]["type"], "shadow_mismatch")

    def test_shadow_length_disagreement_is_named(self):
        img = clean_image()
        sh = shadow_of(img)[:-1]
        res = V.verify(img, shadow=sh)
        self.assertEqual(res["first_break"]["type"], "shadow_mismatch")
        self.assertIn("card has", res["first_break"]["detail"])


if __name__ == "__main__":
    unittest.main()
