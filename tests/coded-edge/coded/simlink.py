"""A simulated coordinator + ESP-MESH link, same interface as `dispatch.Link`.

T-04 needs the fault matrix without a board: the real link is broken (T-09/T-10/
T-11) and the工单 forbids burning firmware again.  So this module answers the
same request lines the coordinator answers (测试/协议.md, verified on the boards
in T-02) and adds the two things the real link does badly:

    land_rate   a reply may never arrive at all (T-10: 7 of 30 inside the window)
    late_rate   a reply arrives, but only after the window - unusable, counted apart
    delays_s    how long a landing reply takes (T-10 measured 0.076 .. 4.969 s)

Fault injection keeps exactly the protocol's meaning - `f=1` flips the value but
leaves the checksum on the old value, `f=2` flips value *and* checksum, `d=1`
never answers, `y=ms` answers that much later - so a matrix row here and a row
of `raw/T-02-verify5.log` can be read side by side.

Time is virtual (`Clock`): the driver's sleeps move it instantly, so a 4.97 s
straggler costs microseconds of wall clock and the timing columns are exact
model seconds, not noisy wall-clock readings.  Every script says so explicitly.
"""
import json
import random

import dispatch
import tasks

P = tasks.P
LINE_MAX = 254          # 254 B carried, 255 B refused (协议.md, raw/T-02-long3.log)
MAX_CRC_BYTES = 64      # coded_op CO_MAX_BYTES
HEXD = "0123456789abcdef"

IDEAL = {
    "name": "ideal",
    "land_rate": 1.0,
    "delays_s": [0.0],
    "note": "every shard answers, at once: upper bound of the encoding logic itself",
    "source": "T-04 §Gary 修订 2",
}

MEASURED = {
    "name": "measured",
    # T-10's 30 single-shard requests: 7 paired inside the 6 s timeout, 4 that
    # arrived only after it, 19 with no reply at all (raw/T-10-after-patient.json,
    # summary.n_replied=7 of n_singles=30).  T-12 §3: the window is the honest
    # denominator, so the landing rate is 7/30 and the late 4 are a class apart.
    "land_landed": 7,
    "land_sent": 30,
    "late_count": 4,
    "land_rate": 7.0 / 30.0,
    "late_rate": 4.0 / 30.0,
    "delays_s": [0.0758, 0.1367, 0.4015, 1.0650, 2.5424, 2.5778, 4.9693],
    "note": "7 of 30 single-shard requests landed inside the 6 s window; 4 more "
            "arrived only after it and are counted separately (late_rate), so "
            "they never become answers; a landing delay is drawn uniformly from "
            "the 7 paired dt values (min 0.076 / median 1.065 / max 4.969 s)",
    "source": "raw/T-10-after-patient.json (summary.n_replied=7 of n_singles=30 "
              "inside the 6 s timeout, 4 late; runs[].dt) - T-09 parity 3/10 is "
              "the whole-run cross-check",
}

PROFILES = {"ideal": IDEAL, "measured": MEASURED}


class Clock:
    """Virtual seconds: sleeping advances time without spending it."""

    def __init__(self, start=0.0):
        self._now = float(start)

    def monotonic(self):
        return self._now

    def perf_counter(self):
        return self._now

    def sleep(self, seconds):
        self.advance(seconds)

    def advance(self, seconds):
        if seconds and seconds > 0:
            self._now += float(seconds)
        return self._now


class TimeModule:
    """Stands in for the `time` module inside dispatch (monotonic + sleep only)."""

    def __init__(self, clock):
        self._clock = clock

    def monotonic(self):
        return self._clock.monotonic()

    def sleep(self, seconds):
        self._clock.sleep(seconds)


class virtual_time:
    """`with simlink.virtual_time(clock):` - dispatch sees model seconds."""

    def __init__(self, clock):
        self.clock = clock
        self._prev = None

    def __enter__(self):
        self._prev = dispatch.time
        dispatch.time = TimeModule(self.clock)
        return self.clock

    def __exit__(self, exc_type, exc, tb):
        dispatch.time = self._prev
        return False


def _err(i, r, code):
    return {"k": "r", "i": i, "r": r, "s": "err", "e": {"c": code}}


def _hex_ok(text):
    return all(c in HEXD for c in text)


def board_reply(line):
    """The reply one request line produces, or the coordinator's refusal.

    Mirrors `coded_op.c` + the coordinator's `CONSOLE_LINE_MAX` shell: an
    over-long line comes back as a whole-line `E_TOO_LONG` rejection with no
    answer in it, and nothing of it is executed.
    """
    if len(line.encode()) > LINE_MAX:
        return {"kind": "result", "status": "rejected",
                "error": {"code": "E_TOO_LONG"}, "from": "coordinator",
                "to": "sender", "limit": LINE_MAX}
    try:
        req = json.loads(line)
    except ValueError:
        return _err(None, None, "E_BAD_ARG")
    if not isinstance(req, dict):
        return _err(None, None, "E_BAD_ARG")
    i, r = req.get("i"), req.get("r", 0)
    if not isinstance(i, int) or not isinstance(r, int):
        return _err(i, r, "E_BAD_ARG")
    if req.get("t") != "cc":
        return _err(i, r, "E_UNKNOWN_TYPE")
    op = req.get("o")
    if op not in ("mv", "crc"):
        return _err(i, r, "E_CAP_MISSING")
    if op == "mv":
        w, n = req.get("w"), req.get("n")
        M, vec_hex = req.get("M"), req.get("v")
        if not (isinstance(w, int) and isinstance(n, int)
                and 1 <= w and 1 <= n and w * n <= tasks.MAX_CELLS):
            return _err(i, r, "E_BAD_ARG")
        if not (isinstance(M, str) and isinstance(vec_hex, str)
                and len(M) == 4 * w * n and len(vec_hex) == 4 * n
                and _hex_ok(M) and _hex_ok(vec_hex)):
            return _err(i, r, "E_BAD_ARG")
        cells = [int(M[4 * t:4 * t + 4], 16) for t in range(w * n)]
        vec = [int(vec_hex[4 * t:4 * t + 4], 16) for t in range(n)]
        out = "".join("%04x" % (sum(cells[j * n + b] * vec[b] for b in range(n)) % P)
                      for j in range(w))
    else:
        payload = req.get("v")
        if not (isinstance(payload, str) and len(payload) % 2 == 0
                and 0 < len(payload) // 2 <= MAX_CRC_BYTES and _hex_ok(payload)):
            return _err(i, r, "E_BAD_ARG")
        out = "%08x" % tasks.crc32_ieee(bytes.fromhex(payload))
    csum = dispatch.crc16_ccitt(out.encode())
    flip = req.get("f", 0)
    if flip in (1, 2):
        out = out[:-1] + HEXD[int(out[-1], 16) ^ 1]
        if flip == 2:
            csum = dispatch.crc16_ccitt(out.encode())
    return {"k": "r", "i": i, "r": r, "s": "ok", "v": out, "c": "%04x" % csum}


class SimLink:
    """One console session against a simulated coordinator; no file descriptor.

    `send` takes exactly the lines `dispatch.Link.send` takes and refuses an
    over-long one the same way (ValueError, nothing on the wire).  `pump` returns
    `[(t, reply)]` like the real link, so `dispatch.collect` runs unchanged.
    """

    def __init__(self, profile=IDEAL, seed=0, clock=None):
        self.profile = profile
        self.name = profile["name"]
        self.land_rate = profile["land_rate"]
        self.late_rate = profile.get("late_rate", 0.0)
        self.delays_s = list(profile["delays_s"])
        self.clock = clock or Clock()
        self.seed = seed
        self.rng = random.Random(seed)
        self.port = "sim:%s" % self.name
        self.mac = "02:00:00:00:00:05"
        self.echo = False
        self.lines = []
        self.sent = []
        self.pending = []        # [(due, object)]
        self.schedule = {}       # shard -> what the link did with it
        self.fates = []          # one fate per request, in send order
        self.rejections = []     # whole-line refusals (E_TOO_LONG ...)
        self.n_sent = 0
        self.n_landed = 0
        self.n_late = 0
        self.closed = False

    def send(self, line):
        if len(line.encode()) > LINE_MAX:
            raise ValueError("request is %d B, over the %d B line cap"
                             % (len(line.encode()), LINE_MAX))
        now = self.clock.monotonic()
        self.sent.append(line)
        self.n_sent += 1
        if self.echo:
            print(">>> %s" % line, flush=True)
        rep = board_reply(line)
        if "k" not in rep:                      # refused whole, nothing executed
            self.pending.append((now, rep))
            return now
        req = json.loads(line)
        # One cumulative draw for the fate, and the delay always drawn, so a run's
        # fate does not depend on which fault was injected (the matrix compares F1
        # with F3/F4/F5) and the two rates are joint, not conditional: 7/30 land,
        # 4/30 arrive late, 19/30 are lost.
        roll = self.rng.random()
        delay = self.rng.choice(self.delays_s)
        landed = roll < self.land_rate
        late = self.land_rate <= roll < self.land_rate + self.late_rate
        injected = dict((k, req[k]) for k in ("f", "d", "y") if k in req)
        silent = req.get("d") == 1
        due = now + delay + req.get("y", 0) / 1000.0
        if late:
            due = None                # arrival time past the window was never recorded
        shard = req.get("r", 0)
        fate = {"due_s": None if due is None else round(due, 4),
                "landed": landed and not silent, "late": late and not silent,
                "silent": silent, "injected": injected,
                "task_id": req.get("i"), "link_delay_s": round(delay, 4)}
        self.schedule[shard] = fate
        self.fates.append(dict(fate))
        if landed and not silent:
            self.pending.append((due, rep))
            self.n_landed += 1
        elif late and not silent:
            self.n_late += 1
        return now

    def pump(self, until):
        out = []
        while True:
            if not self.pending:
                self.clock.advance(until - self.clock.monotonic())
                return out
            due = min(p[0] for p in self.pending)
            if due > until:
                self.clock.advance(until - self.clock.monotonic())
                return out
            self.clock.advance(due - self.clock.monotonic())
            now = self.clock.monotonic()
            ready = [p for p in self.pending if p[0] <= now]
            self.pending = [p for p in self.pending if p[0] > now]
            for _, obj in ready:
                if "k" in obj:
                    self.lines.append(json.dumps(obj, sort_keys=True))
                    out.append((now, dict(obj)))
                else:
                    self.rejections.append({"t": round(now, 4), "rep": obj})


    def close(self):
        self.closed = True

