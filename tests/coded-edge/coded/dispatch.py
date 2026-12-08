"""Send coded shards to the mini team and decode from any k replies (stdlib).

Transport: the coordinator's USB console (`/dev/cu.usbserial-COORD`), one
NDJSON request per line (测试/协议.md).  `"to":"coordinator"` makes the
coordinator compute locally; any other request is broadcast over ESP-MESH, so
*both* S3 boards compute every logical shard and both answers come back.  This
module therefore separates

    logical shards   what was encoded and sent (n requests)
    physical copies  how many times each shard was actually computed

and never calls the second one independent of the first (T-03, 报告里分开写).
"""
import json
import os
import select
import termios
import time

import codec
import tasks

LINE_MAX = 254

# Ports as constants, never a glob: /dev/cu.usbmodem-X is off limits.
PORT_MAC = {
    "/dev/cu.usbserial-COORD": "02:00:00:00:00:01",   # coordinator
    "/dev/cu.usbmodem-A": "02:00:00:00:00:02",     # S3 unit A
    "/dev/cu.usbmodem-B": "02:00:00:00:00:03",     # S3 unit B
}
HOST_PORT = "/dev/cu.usbserial-COORD"
ALLOWED = set(PORT_MAC)
FORBIDDEN = {"/dev/cu.usbmodem-X"}


class CannotReconstruct(Exception):
    """Fewer than k shards arrived (or none was valid): the answer is unknown.
    Not zero, not a partial row, not the first k values that happened to land
    (L02)."""

    def __init__(self, msg, result=None):
        super().__init__(msg)
        self.result = result


class Unverified(CannotReconstruct):
    """Exactly k shards arrived, so nothing was left over to cross-check.

    A checksum-consistent lie is invisible in that case (T-04 F6@k, three false
    accepts in the measured-link matrix), and `ok` cannot settle it: `ok` is a
    comparison against a reference answer that only a test has.  So the
    shipping path raises instead of handing back `ok=True`; `policy="accept_k"`
    is the explicit opt-in for the old behaviour (T-12 A)."""


POLICIES = ("strict", "accept_k")


def crc16_ccitt(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def parse_reply(line):
    """One cc reply out of a console line, or None.

    The coordinator prefixes mesh replies with `[mesh] ` and local ones with
    `[local] `; boot logs share the line, so locate the object, do not assume
    the line starts with it.  `via` records which path answered - the reply
    itself carries no board identity, so this is as close as the protocol gets.
    """
    i = line.find('{"k":"r"')
    if i < 0:
        return None
    try:
        obj = json.loads(line[i:])
    except ValueError:
        return None
    if not isinstance(obj, dict) or obj.get("k") != "r":
        return None
    head = line[:i]
    obj["via"] = "mesh" if "[mesh]" in head else ("local" if "[local]" in head else "?")
    return obj


class Link:
    """One serial session; the board is reset only when the port is opened."""

    def __init__(self, port=HOST_PORT, baud=115200):
        if port in FORBIDDEN or port not in ALLOWED:
            raise SystemExit("refusing port %s (allowed: %s)" % (port, sorted(ALLOWED)))
        self.port = port
        self.mac = PORT_MAC[port]
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        speed = getattr(termios, "B%d" % baud)
        attrs = termios.tcgetattr(self.fd)
        attrs[0] = 0
        attrs[1] = 0
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attrs[3] = 0
        attrs[4] = speed
        attrs[5] = speed
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        self.buf = ""
        self.lines = []
        self.echo = False      # bench --verbose: print sent/received lines live

    def send(self, line):
        if len(line.encode()) > LINE_MAX:
            raise ValueError("request is %d B, over the %d B line cap"
                             % (len(line.encode()), LINE_MAX))
        os.write(self.fd, (line + "\n").encode())
        if self.echo:
            print(">>> %s" % line, flush=True)
        return time.monotonic()

    def pump(self, until):
        """Read console lines until `until` (monotonic); return [(t, reply)]."""
        out = []
        while time.monotonic() < until:
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if not r:
                continue
            try:
                data = os.read(self.fd, 4096)
            except OSError:
                break
            if not data:
                break
            self.buf += data.decode("utf-8", "replace")
            while "\n" in self.buf:
                line, _, self.buf = self.buf.partition("\n")
                self.lines.append(line.rstrip("\r"))
                if self.echo:
                    print("<   %s" % line.rstrip("\r")[:150], flush=True)
                rep = parse_reply(line)
                if rep is not None:
                    out.append((time.monotonic(), rep))
        return out

    def close(self):
        try:
            termios.tcflush(self.fd, termios.TCIOFLUSH)
        finally:
            os.close(self.fd)


def cells_from_hex(vhex, cells):
    if len(vhex) != 4 * cells:
        return None
    try:
        return [int(vhex[4 * k:4 * k + 4], 16) for k in range(cells)]
    except ValueError:
        return None


def collect(link, ids, cells, t0, timeout, early, recorder=None, run=0, tag="",
            req_lines=None, sent_at=None, verify_crc=True):
    """Wait for replies until `early` distinct shards arrived or the timeout.

    A reply counts only if its task id / shard number match, its status is ok,
    its value has the right width and its CRC16 matches the value it carries.
    Everything else is recorded as rejected - never used as an answer.

    `verify_crc=False` is the T-04 mutation only: it turns the checksum check off
    to prove the matrix notices a missing check (F5 becomes a false accept).  No
    shipped path passes it.
    """
    got, arrivals, copies, rejected, stale = {}, {}, {}, [], []
    deadline = t0 + timeout
    while True:
        now = time.monotonic()
        if len(got) >= early or now >= deadline:
            break
        for t, rep in link.pump(min(deadline, now + 0.5)):
            shard = rep.get("r")
            if shard not in ids or rep.get("i") != ids[shard]:
                # A reply to an earlier request (the mesh keeps answering after
                # we stopped waiting) is not an answer to this one.  Kept apart
                # from `rejected` so a stale copy is never read as corruption.
                stale.append({"t": round(t - t0, 3), "why": "not this run", "rep": rep})
                continue
            if rep.get("s") != "ok":
                rejected.append({"t": round(t - t0, 3), "why": "error reply", "rep": rep})
                continue
            vhex = rep.get("v", "")
            vals = cells_from_hex(vhex, cells)
            if vals is None:
                rejected.append({"t": round(t - t0, 3), "why": "bad value width", "rep": rep})
                continue
            if verify_crc and rep.get("c") != "%04x" % crc16_ccitt(vhex.encode()):
                rejected.append({"t": round(t - t0, 3), "why": "crc16 mismatch", "rep": rep})
                continue
            duplicate = shard in got
            copies[shard] = copies.get(shard, 0) + 1
            if not duplicate:
                got[shard] = vhex
                arrivals[shard] = t
            if recorder is not None:
                recorder.write({
                    "run": run, "tag": tag, "shard": shard, "task_id": rep.get("i"),
                    "in": (req_lines or {}).get(shard),
                    "v": vhex, "c": rep.get("c"), "via": rep.get("via"),
                    "sent_t": round(((sent_at or {}).get(shard, t0)) - t0, 4),
                    "recv_t": round(t - t0, 4), "dt_s": round(t - t0, 4),
                    "duplicate": duplicate, "port": link.port,
                    "port_mac": link.mac,
                })
    times = sorted(arrivals.values())
    return {"got": got, "arrivals": arrivals, "copies": copies,
            "rejected": rejected, "stale": stale, "times": times}


def run_coded_mv(link, task, encoding, n, k, timeout=40.0, early_stop=None,
                 to_local=(), first_id=1000, recorder=None, run=0, gap=0.2,
                 policy="strict"):
    """Encode, send n shard lines, decode from any k of them, check bit-exactly.

    early_stop defaults to k: the point of coding is not waiting for the n-k
    shards that are missing or slow.

    `policy` is Gary's T-04 ruling, shipped as the default (T-12 A):
      "strict"    if only exactly k shards arrived, refuse - nothing was left
                  over to cross-check, so the run raises `Unverified` and
                  carries no answer row at all;
      "accept_k"  the old behaviour, decode and mark the row `accepted_k`.
    """
    if policy not in POLICIES:
        raise ValueError("policy must be one of %r, not %r" % (POLICIES, policy))
    if k > n:
        raise ValueError("k > n")
    gen = codec.generator(encoding, n, k)
    shards = codec.encode_rows(task["blocks"], gen)
    w = task["block_rows"]
    ids = {s: first_id + s for s in range(n)}
    reqs = [tasks.mv_request(ids[s], s, shards[s], task["x"], to_local=(s in to_local))
            for s in range(n)]
    t0 = time.monotonic()
    sent_at = {}
    for shard, req in enumerate(reqs):
        sent_at[shard] = link.send(req)
        time.sleep(gap)
    col = collect(link, ids, w, t0, timeout, k if early_stop is None else early_stop,
                  recorder, run, encoding, dict(enumerate(reqs)), sent_at)
    result = {
        "run": run, "encoding": encoding, "n": n, "k": k, "seed": task["seed"],
        "w": w, "vec_len": task["vec_len"], "shards_used": sorted(col["got"]),
        "copies": {str(s): c for s, c in sorted(col["copies"].items())},
        "arrived": len(col["got"]), "rejected": len(col["rejected"]),
        "stale": len(col["stale"]),
        "t_k_s": round(col["times"][k - 1] - t0, 3) if len(col["times"]) >= k else None,
        "t_last_s": round(col["times"][-1] - t0, 3) if col["times"] else None,
        "req_bytes": [len(r) for r in reqs], "port": link.port, "mac": link.mac,
        "physical_copies": sum(col["copies"].values()),
        "to_local": sorted(to_local),
    }
    if len(col["got"]) < k:
        result["ok"] = False
        result["cannot"] = "%d of %d shards arrived, %d needed" % (len(col["got"]), n, k)
        raise CannotReconstruct(result["cannot"], result)
    t1 = time.monotonic()
    vals = dict((s, cells_from_hex(col["got"][s], w)) for s in col["got"])
    try:
        blocks, crosschecks = codec.decode_consistent(gen, vals, k, w)
    except codec.InconsistentShards as exc:
        result["ok"] = False
        result["corrupt"] = True
        result["cannot"] = str(exc)
        raise CannotReconstruct(str(exc), result)
    result["crosschecks"] = crosschecks
    if crosschecks == 1:
        result["crosscheck_note"] = "exactly k shards arrived: a wrong shard is undetectable here"
        if policy == "strict":
            result["ok"] = False
            result["status"] = "unverified"
            result["unverified"] = True
            result["cannot"] = ("exactly k shards arrived: nothing left to cross-check, "
                                "so no answer is handed back")
            raise Unverified(result["cannot"], result)
        result["status"] = "accepted_k"
    else:
        result["status"] = "verified"
    result["decode_ms"] = round((time.monotonic() - t1) * 1000, 3)
    chk = tasks.check_mv(blocks, task)
    result.update({"ok": chk["ok"], "got": chk["got"], "first_diff": chk["first_diff"],
                   "wall_s": round(time.monotonic() - t0, 3)})
    return result


def run_direct_mv(link, task, timeout=40.0, first_id=3000, recorder=None, run=0, gap=0.2):
    """The uncoded control: k original blocks, no redundancy, all k are needed."""
    k, w = task["k"], task["block_rows"]
    ids = {s: first_id + s for s in range(k)}
    t0 = time.monotonic()
    sent_at, req_lines = {}, {}
    for s in range(k):
        req_lines[s] = tasks.mv_request(ids[s], s, task["blocks"][s], task["x"])
        sent_at[s] = link.send(req_lines[s])
        time.sleep(gap)
    col = collect(link, ids, w, t0, timeout, k, recorder, run, "direct",
                  req_lines, sent_at)
    result = {
        "run": run, "encoding": "direct", "n": k, "k": k, "seed": task["seed"],
        "w": w, "vec_len": task["vec_len"], "shards_used": sorted(col["got"]),
        "copies": {str(s): c for s, c in sorted(col["copies"].items())},
        "arrived": len(col["got"]), "rejected": len(col["rejected"]),
        "stale": len(col["stale"]),
        "t_k_s": round(col["times"][-1] - t0, 3) if len(col["times"]) >= k else None,
        "t_last_s": round(col["times"][-1] - t0, 3) if col["times"] else None,
        "req_bytes": [tasks.line_bytes(w, task["vec_len"])] * k,
        "port": link.port, "mac": link.mac,
        "physical_copies": sum(col["copies"].values()), "to_local": [],
    }
    if len(col["got"]) < k:
        result["ok"] = False
        result["cannot"] = "%d of %d blocks arrived, %d needed" % (len(col["got"]), k, k)
        raise CannotReconstruct(result["cannot"], result)
    blocks = [cells_from_hex(col["got"][s], w) for s in range(k)]
    chk = tasks.check_mv(blocks, task)
    result.update({"ok": chk["ok"], "got": chk["got"], "first_diff": chk["first_diff"],
                   "decode_ms": 0.0, "wall_s": round(time.monotonic() - t0, 3)})
    return result


def run_crc_repetition(link, task, n=3, timeout=40.0, first_id=5000, recorder=None,
                       run=0, gap=0.2):
    """Non-linear control: the same crc payload n times; any one copy is enough,
    copies that disagree raise CopyMismatch instead of being voted on."""
    ids = {s: first_id + s for s in range(n)}
    t0 = time.monotonic()
    sent_at, req_lines = {}, {}
    for s in range(n):
        req_lines[s] = tasks.crc_request(ids[s], s, task["payload"])
        sent_at[s] = link.send(req_lines[s])
        time.sleep(gap)
    col = collect(link, ids, 2, t0, timeout, 1, recorder, run, "repeat",
                  req_lines, sent_at)
    result = {
        "run": run, "encoding": "repeat", "n": n, "k": 1, "seed": task["seed"],
        "shards_used": sorted(col["got"]), "arrived": len(col["got"]),
        "copies": {str(s): c for s, c in sorted(col["copies"].items())},
        "rejected": len(col["rejected"]), "stale": len(col["stale"]),
        "t_k_s": round(col["times"][0] - t0, 3) if col["times"] else None,
        "t_last_s": round(col["times"][-1] - t0, 3) if col["times"] else None,
        "req_bytes": [len(tasks.crc_request(ids[0], 0, task["payload"]))] * n,
        "port": link.port, "mac": link.mac,
        "physical_copies": sum(col["copies"].values()), "to_local": [],
    }
    if not col["got"]:
        result["ok"] = False
        result["cannot"] = "no copy of the crc payload arrived"
        raise CannotReconstruct(result["cannot"], result)
    got_hex = codec.repetition_decode([col["got"][s] for s in sorted(col["got"])])
    chk = tasks.check_crc(got_hex, task)
    result.update({"ok": chk["ok"], "got": got_hex, "first_diff": chk["first_diff"],
                   "decode_ms": 0.0, "wall_s": round(time.monotonic() - t0, 3)})
    return result


class Recorder:
    """One JSONL file per (encoding, seed); every shard reply is a line."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "w", encoding="utf-8")

    def write(self, obj):
        self.f.write(json.dumps(obj, sort_keys=True) + "\n")
        self.f.flush()

    def close(self):
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


