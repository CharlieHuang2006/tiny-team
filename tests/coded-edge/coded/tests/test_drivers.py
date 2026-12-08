"""End-to-end runs of the two hardware drivers against a simulated mesh.

`FakeMesh` stands in for the coordinator console: it parses the same request
lines the firmware parses, computes the same answers with the same codec, and
honours the protocol's fault keys (f / d / y).  Two boards answer every
broadcast, one answers a `to":"coordinator"` request - exactly the topology the
real bench has, so the drivers' counting of logical shards vs physical copies
is exercised, not bypassed.

No hardware: bench.main() and faults.main() are run with dispatch.Link patched.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bench  # noqa: E402
import codec  # noqa: E402
import dispatch  # noqa: E402
import faults  # noqa: E402
import tasks  # noqa: E402

HEXD = "0123456789abcdef"


def co_reply(req):
    """The coordinator's answer to one `cc` request (coded_op.c semantics)."""
    if req.get("o") == "mv":
        w, n = int(req["w"]), int(req["n"])
        cells = [int(req["M"][4 * i:4 * i + 4], 16) for i in range(w * n)]
        vec = [int(req["v"][4 * i:4 * i + 4], 16) for i in range(n)]
        vhex = "".join("%04x" % (sum(cells[j * n + b] * vec[b] for b in range(n))
                                 % codec.P) for j in range(w))
    elif req.get("o") == "crc":
        vhex = "%08x" % tasks.crc32_ieee(bytes.fromhex(req["v"]))
    else:
        return {"k": "r", "i": req.get("i"), "r": req.get("r"), "s": "err",
                "e": {"c": "E_CAP_MISSING"}}
    csum = dispatch.crc16_ccitt(vhex.encode())
    if req.get("f") in (1, 2):
        vhex = vhex[:-1] + HEXD[int(vhex[-1], 16) ^ 1]
        if req["f"] == 2:
            csum = dispatch.crc16_ccitt(vhex.encode())
    return {"k": "r", "i": req.get("i"), "r": req.get("r"), "s": "ok",
            "v": vhex, "c": "%04x" % csum}


class FakeMesh:
    """Two S3 boards behind one console; replies come back on the mesh path."""

    def __init__(self, port=dispatch.HOST_PORT, boards=2, via="mesh"):
        self.port = port
        self.mac = dispatch.PORT_MAC.get(port, "02:00:00:00:00:05")
        self.boards = boards
        self.via = via
        self.sent = []
        self.pending = []
        self.closed = False

    def send(self, line):
        assert len(line.encode()) <= dispatch.LINE_MAX, "over-long line got sent"
        self.sent.append(line)
        req = json.loads(line)
        now = time.monotonic()
        if req.get("d"):
            return now                      # silence is a fault too
        local = req.get("to") == "coordinator"
        rep = co_reply(req)
        rep["via"] = "local" if local else self.via
        due = now + req.get("y", 0) / 1000.0
        for _ in range(1 if local else self.boards):
            self.pending.append((due, rep))
        return now

    def pump(self, until):
        now = time.monotonic()
        ready = [p for p in self.pending if p[0] <= now]
        if not ready:
            if now >= until:
                return []
            time.sleep(min(0.005, max(until - now, 0.0)))
            return []
        self.pending = [p for p in self.pending if p[0] > now]
        return [(now, json.loads(json.dumps(rep))) for _, rep in ready]

    def close(self):
        self.closed = True


def run_main(module, argv, link):
    with mock.patch.object(dispatch, "Link", lambda port=dispatch.HOST_PORT: link), \
            mock.patch.object(sys, "argv", argv):
        module.main()


class TestBenchDriver(unittest.TestCase):
    def test_mv_benchmark_runs_green_and_counts_physical_copies(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "mv.jsonl")
            summ = os.path.join(d, "mv-summary.json")
            link = FakeMesh()
            run_main(bench, ["bench.py", "--task", "mv", "--runs", "2", "--runs-all", "1",
                             "--vec-len", "4", "--seed", "7", "--timeout", "1.0",
                             "--gap", "0", "--boot", "0", "--out", out,
                             "--summary", summ], link)
            data = json.load(open(summ, encoding="utf-8"))
            s = data["summary"]
            self.assertEqual(s["coded_ok"], 3)
            self.assertEqual(s["direct_ok"], 3)
            self.assertEqual(s["redundancy"], 1.5)
            # the run that waits for all n shards sees both boards answer each
            # logical shard; the early-stopped ones stop at k
            self.assertEqual(data["runs"][2]["coded"]["physical_copies"], 6)
            # one serial read can carry more than the k-th reply; those extra
            # shards are used for cross-checking, never thrown away
            self.assertGreaterEqual(data["runs"][0]["coded"]["arrived"], 2)
            self.assertTrue(link.closed)
            with open(out, encoding="utf-8") as f:
                lines = [json.loads(x) for x in f]
            self.assertTrue(lines)
            self.assertTrue(all(ln["via"] == "mesh" for ln in lines))
            self.assertTrue(all("in" in ln and json.loads(ln["in"]) for ln in lines))

    def test_local_shard_takes_the_local_path_and_one_copy(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "local.jsonl")
            summ = os.path.join(d, "local-summary.json")
            link = FakeMesh()
            run_main(bench, ["bench.py", "--task", "mv", "--runs", "1", "--vec-len", "4",
                             "--seed", "11", "--timeout", "1.0", "--gap", "0",
                             "--boot", "0", "--to-local", "0", "--out", out,
                             "--summary", summ], link)
            data = json.load(open(summ, encoding="utf-8"))
            self.assertEqual(data["summary"]["coded_ok"], 1)
            self.assertEqual(data["summary"]["to_local"], [0])
            vias = [json.loads(x)["via"] for x in open(out, encoding="utf-8")]
            self.assertIn("local", set(vias))
            self.assertIn("mesh", set(vias))

    def test_crc_repetition_benchmark_runs_green(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "crc.jsonl")
            summ = os.path.join(d, "crc-summary.json")
            link = FakeMesh()
            run_main(bench, ["bench.py", "--task", "crc", "--encoding", "repeat",
                             "--n", "3", "--k", "1", "--runs", "2", "--crc-len", "16",
                             "--seed", "5", "--timeout", "1.0", "--gap", "0",
                             "--boot", "0", "--out", out, "--summary", summ], link)
            s = json.load(open(summ, encoding="utf-8"))["summary"]
            self.assertEqual(s["coded_ok"], 2)
            self.assertEqual(s["coded_attempts"], 2)


class TestFaultDriver(unittest.TestCase):
    def test_whole_matrix_meets_expectations(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "faults.jsonl")
            summ = os.path.join(d, "faults-summary.json")
            link = FakeMesh()
            run_main(faults, ["faults.py", "--runs", "1", "--vec-len", "4", "--seed", "3",
                              "--timeout", "2.0", "--gap", "0", "--boot", "0",
                              "--out", out, "--summary", summ], link)
            data = json.load(open(summ, encoding="utf-8"))
            self.assertTrue(data["summary"]["all_expected"],
                            json.dumps(data["summary"], indent=1))
            cases = dict((c["case"], c) for c in data["cases"])
            self.assertEqual(cases["drop-too-many"]["observed"][:7], "refused")
            self.assertEqual(cases["self-consistent-wrong-f2-spare"]["observed"][:7],
                             "refused")
            # n = k and one shard lies: MDS cannot tell, and the record says so
            bad = cases["self-consistent-wrong-f2-minimum"]
            self.assertTrue(bad["ok"])
            self.assertFalse(bad["matches_truth"])
            self.assertEqual(cases["bad-checksum-f1"]["observed"], "decoded")
            self.assertGreaterEqual(cases["bad-checksum-f1"]["rejected"], 1)
            self.assertEqual(cases["silent-copies-d1"]["arrived"], [0, 1])
            self.assertEqual(cases["repeat-f2-disagree"]["observed"][:7], "refused")
            self.assertLess(cases["straggler-y1500"]["early_t_s"], 1.5)

    def test_straggler_case_stops_at_k_not_at_all_sent(self):
        case = dict((c[0], c) for c in faults.CASES)["straggler-y1500"]
        self.assertEqual(case[7], 2)
        self.assertEqual(sorted(case[4]), [0, 1, 2])


class TestRebootBetweenBatches(unittest.TestCase):
    """The mesh stops retrying after 12 failed attachments (~30 s on 2026-11-28),
    so a long benchmark has to reset the children between batches.  Both halves
    of that are pure enough to check without a board."""

    def test_boundary_fires_between_batches_only(self):
        self.assertFalse(bench.reboot_boundary(0, 2))   # first batch: just booted
        self.assertFalse(bench.reboot_boundary(1, 2))
        self.assertTrue(bench.reboot_boundary(2, 2))    # second batch starts here
        self.assertFalse(bench.reboot_boundary(3, 2))
        self.assertTrue(bench.reboot_boundary(4, 2))
        self.assertFalse(bench.reboot_boundary(4, 0))   # 0 disables the reset

    def test_reset_children_calls_esptool_once_per_port(self):
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)

        with mock.patch.object(bench.subprocess, "run", fake_run):
            bench.reset_children(["/dev/ttyA", "/dev/ttyB"], report=lambda m: None)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "esptool")
        self.assertIn("chip-id", calls[0])
        self.assertEqual(calls[0][2], "/dev/ttyA")
        self.assertEqual(calls[1][2], "/dev/ttyB")

    def test_no_ports_is_a_no_op(self):
        with mock.patch.object(bench.subprocess, "run",
                               side_effect=AssertionError("must not run")):
            bench.reset_children([], report=lambda m: None)



if __name__ == "__main__":
    unittest.main()

