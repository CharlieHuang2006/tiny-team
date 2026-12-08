"""Every vector must still produce exactly the reply that was frozen for it."""
import glob
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.dirname(HERE)
sys.path.insert(0, CODE)

import judge_model as J  # noqa: E402

NORM = {"exact": J.NORM_EXACT, "rstrip_lines": J.NORM_RSTRIP}
VECDIR = os.path.join(CODE, "vectors")


def load():
    out = []
    for path in sorted(glob.glob(os.path.join(VECDIR, "*.json"))):
        with open(path, "r", encoding="utf-8") as f:
            out.append((os.path.basename(path), json.load(f)))
    return out


class Vectors(unittest.TestCase):
    def test_at_least_twenty(self):
        self.assertGreaterEqual(len(load()), 20)

    def test_each_vector_reproduces_its_reply(self):
        for name, doc in load():
            with self.subTest(vector=name):
                lib = J.pack_library([(t, c, NORM[n], bytes.fromhex(h))
                                      for t, c, n, h in doc["entries"]])
                s = J.Session(lib, "B")
                replies = []
                if doc.get("reject"):
                    with self.assertRaises(J.FrameError):
                        for line in doc["frames"]:
                            r = s.feed(line.encode("ascii"))
                            if r:
                                replies.append(r)
                    continue
                for line in doc["frames"]:
                    r = s.feed(line.encode("ascii"))
                    if r:
                        replies.append(r)
                if doc.get("inject"):
                    # the vector is a disagreement between two judges, so it
                    # needs both of them: run A as well and apply the injection
                    sa = J.Session(lib, "A")
                    areplies = []
                    for line in doc["frames"]:
                        r = sa.feed(line.encode("ascii"))
                        if r:
                            areplies.append(r)
                    self.assertEqual(len(areplies), 1, name)
                    pa = J.parse(areplies[0])
                    pb = J.parse(replies[0])
                    a = dict(verdict=pa["verdict"], got_sha=pa["got_sha"], judge="A")
                    b = dict(verdict=pb["verdict"], got_sha=pb["got_sha"], judge="B")
                    inj = doc["inject"]
                    (a if inj["judge"] == "A" else b)["verdict"] = inj["verdict"]
                    replies = [J.assemble_reply(pa["req"], pa["task"], pa["case"],
                                                a, b)]
                self.assertEqual(len(replies), 1, name)
                got = replies[0].decode("ascii").rstrip("\n")
                self.assertEqual(got, doc["reply"], name)

    def test_required_cases_exist(self):
        joined = " ".join(n for n, _ in load())
        for want in ("rstrip", "unknown", "error", "mismatch", "fragments",
                     "duplicate", "oversize"):
            self.assertIn(want, joined)


if __name__ == "__main__":
    unittest.main()
