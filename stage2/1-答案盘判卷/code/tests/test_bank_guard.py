"""S2-11 item 1: the bank guard, and the smoke rule that uses it.

The fake link speaks just enough of the console to answer ASL / ASU / ASY, so
the guard's decisions (upload? refuse? verify again?) are tested without a
board.  `judge_smoke` itself is exercised for real in
`S2-11-judgesmoke.json`, because a fake verdict proves nothing about the card.
"""
import hashlib
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import s211_bank_guard as G      # noqa: E402


def lib_bytes(count=1):
    import judge_model as J

    return J.pack_library([(1, 0, J.NORM_EXACT, bytes(32))] * count)


class FakeLink(object):
    def __init__(self, digests, accept_upload=True, units=("A", "B"),
                 stuck=()):
        self.digests = dict(digests)
        self.accept_upload = accept_upload
        self.units = units
        self.stuck = set(stuck)      # units whose ASL never follows an upload
        self.queue = []
        self.sent = []
        self.pending_sha = None

    def _push(self, line):
        self.queue.append(line)

    def send(self, line):
        if isinstance(line, bytes):
            line = line.decode("ascii")
        line = line.rstrip("\n")
        self.sent.append(line)
        if line.startswith("ASL|"):
            for u in self.units:
                d = self.digests.get(u, "0" * 64)
                ready = 0 if d == "0" * 64 else 1
                self._push("ASL|%s|%d|%d|%s" % (u, ready, ready, d))
        elif line.startswith("ASU|"):
            self.pending_sha = line.split("|")[3]
            if self.accept_upload:
                self._push("ASUOK|1|1|%s" % self.pending_sha)
            else:
                self._push("ASE|bank|sha_mismatch")
        elif line.startswith("ASY|"):
            sha = self.pending_sha or self.digests.get("B", "0" * 64)
            if self.accept_upload and self.pending_sha:
                for u in self.units:
                    if u not in self.stuck:
                        self.digests[u] = sha
                self._push("ASYOK|1|1|%s" % sha)
            else:
                self._push("ASE|sync|sha_mismatch")

    def send_frames(self, frames, gap=0.0):
        for f in frames:
            self.send(f)

    def readline(self, timeout=0.5):
        if not self.queue:
            time.sleep(0.002)
            return None
        return self.queue.pop(0)

    def wait_for(self, prefix, timeout=5.0, req=None, extras=None):
        if isinstance(prefix, str):
            prefix = (prefix,)
        for i, line in enumerate(self.queue):
            if line.startswith(tuple(prefix)):
                del self.queue[i]
                return line
        return None

    def drain(self, seconds=0.3):
        pass


class EnsureBankTest(unittest.TestCase):
    def test_matching_bank_is_not_uploaded(self):
        lib = lib_bytes()
        sha = hashlib.sha256(lib).hexdigest()
        link = FakeLink({"A": sha, "B": sha})
        res = G.ensure_bank(link, lib)
        self.assertFalse(res["uploaded"])
        self.assertEqual(res["digest"], sha)
        self.assertFalse([s for s in link.sent if s.startswith("ASU|")])

    def test_wrong_bank_is_uploaded_and_verified(self):
        lib = lib_bytes()
        sha = hashlib.sha256(lib).hexdigest()
        link = FakeLink({"A": "2e73eaaf" + "0" * 56,
                         "B": "2e73eaaf" + "0" * 56})
        res = G.ensure_bank(link, lib)
        self.assertTrue(res["uploaded"])
        self.assertEqual(res["after"]["A"]["digest"], sha)
        self.assertEqual(res["after"]["B"]["digest"], sha)
        self.assertEqual(res["before"]["A"]["digest"][:8], "2e73eaaf")

    def test_not_ready_unit_is_repaired(self):
        lib = lib_bytes()
        sha = hashlib.sha256(lib).hexdigest()
        link = FakeLink({"A": "0" * 64, "B": sha})
        res = G.ensure_bank(link, lib)
        self.assertTrue(res["uploaded"])
        self.assertEqual(res["after"]["A"]["ready"], 1)
        self.assertEqual(res["after"]["A"]["digest"], sha)

    def test_refused_upload_raises(self):
        lib = lib_bytes()
        link = FakeLink({"A": "0" * 64, "B": "0" * 64}, accept_upload=False)
        with self.assertRaises(G.BankError):
            G.ensure_bank(link, lib)

    def test_unit_that_still_disagrees_raises(self):
        lib = lib_bytes()
        link = FakeLink({"A": "0" * 64, "B": "0" * 64}, stuck=("A",))
        with self.assertRaises(G.BankError):
            G.ensure_bank(link, lib)


class SmokeRuleTest(unittest.TestCase):
    def rows(self, ref, wrong):
        return [dict(solution="ref", verdict=ref),
                dict(solution="wrong0", verdict=wrong)]

    def test_ref_pass_and_wrong_fail_is_ok(self):
        self.assertTrue(G.smoke_ok(self.rows("PASS", "FAIL")))

    def test_ref_fail_is_not_ok(self):
        self.assertFalse(G.smoke_ok(self.rows("FAIL", "FAIL")))

    def test_wrong_pass_is_not_ok(self):
        self.assertFalse(G.smoke_ok(self.rows("PASS", "PASS")))

    def test_missing_row_is_not_ok(self):
        self.assertFalse(G.smoke_ok(self.rows("PASS", "FAIL")[:1]))


if __name__ == "__main__":
    unittest.main()
