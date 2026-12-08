"""Every vector must still produce the frozen bytes, and verify clean."""
import glob
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import bb_model as M    # noqa: E402
import bb_verify as V   # noqa: E402

VECDIR = os.path.join(CODE, "vectors")


def load_all():
    out = []
    for path in sorted(glob.glob(os.path.join(VECDIR, "*.json"))):
        with open(path, "r", encoding="utf-8") as f:
            out.append((os.path.basename(path), json.load(f)))
    return out


class Vectors(unittest.TestCase):
    def test_at_least_twenty(self):
        self.assertGreaterEqual(len(load_all()), 20)

    def test_each_vector_matches_its_frozen_digest(self):
        for name, doc in load_all():
            with self.subTest(vector=name):
                img = M.run_events(doc["events"])
                self.assertEqual(hashlib.sha256(img).hexdigest(), doc["sha256"],
                                 "%s moved" % name)
                recs, tail = M.parse_records(img)
                self.assertIsNone(tail)
                self.assertEqual(len(recs), doc["records"], name)

    def test_every_vector_verifies_clean(self):
        for name, doc in load_all():
            with self.subTest(vector=name):
                img = M.run_events(doc["events"])
                res = V.verify(img)
                self.assertTrue(res["ok"], "%s: %r" % (name, res["first_break"]))

    def test_required_cases_exist(self):
        names = [n for n, _ in load_all()]
        joined = " ".join(names)
        for want in ("frag-lost", "non-utf8", "empty-payload", "boot-count",
                     "300-bytes", "1024-bytes"):
            self.assertIn(want, joined)


if __name__ == "__main__":
    unittest.main()
