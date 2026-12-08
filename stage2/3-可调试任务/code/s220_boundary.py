#!/usr/bin/env python3
"""s220_boundary -- the boundary set for the payload parse-tree limit.

    python3 s220_boundary.py --calc                 # the arithmetic, no board
    python3 s220_boundary.py --host                 # task_check + model, no board
    python3 s220_boundary.py --live --out ../实操测试数据/S2-27-boundary.jsonl

S2-14 showed the board refusing 48 cases at `S3 tree check` while
`task_check` / `task_model` / `runner.py` all promise "value depth <= 4 is
legal".  The board's `tree_ok()` was counting the *parse tree* with
`S2_TREE_DEPTH 8`, and `s216_depth.payload_depth()` is the ruler that replays
those 528 rows with 0 disagreements (S2-16).

The rule: the only gate on value shape is the value-depth limit 4; the
parse-tree limit is a stack guard whose value is the tree depth of the deepest
payload the contract allows -- not an arbitrary large number.

S2-27 widened the contract on the args side: before it, the `args` list itself
counted as a container level, so an argument could only be 3 deep
(`CONTRACT_VALUE_DEPTH` was 4 for `expect`, 3 per argument).  Now every
argument value and `expect` each get 4 levels; the `args` arm only has to hold
at most `MAX_ARGS` values.  This module models the *current* rule on both
sides, so old S2-20 numbers (payload 10, measured 11) are history: the same
arithmetic is now

  * `mp_depth(v) <= 2 * value_depth(v) + 1` (bracket + testlist_comp per
    level, equality for a chain of two-item containers);
  * `expect` may be 4 containers deep -> `mp_depth <= 9`;
  * `args` travels as a tuple, itself one container, so each argument may be
    4 containers deep -> `mp_depth(tuple(args)) <= 2 + 9 = 11`;
  * payload = `1 + max(args, expect)` -> **12** on this model.

That model is a *lower bound* on the real parse tree (`s220_tree_depth.py`
measures it with the v1.29.0 parser): empty and one-item containers, and
`testlist_star_expr`, cost nodes the model does not count, so real depths run
0..2 nodes higher, and a fully constant payload folds into one object
(depth 1).  The constant is therefore set from the measurement:

    sweeping every legal shape (each level arity <= 2, list/tuple, empty
    containers -- more items never add a node) the deepest real tree is
    **13**: the args arm with a 4-deep two-item chain,
    `(([[[0,0],[0,0]],[[0,0],[0,0]]],[[[0,0],[0,0]],[[0,0],[0,0]]]],), 0)`.

`s220_tree_depth.py --legal` is the measuring tool and `--calc` prints the
constants; `DEEPEST_MEASURED` below is that number, and `S2_TREE_DEPTH = 13`
is exactly it (a payload at 14 or deeper is value-illegal, so the value rule
refuses it anyway).

Everything below is checked by `tests/test_s220_boundary.py`; the verdict that
counts is the board's, in `S2-27-boundary.jsonl`.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import s214_run      # noqa: E402  (model_view: the A/B pair rule)
import s216_depth    # noqa: E402  (mp_depth, payload_depth: the S2-16 ruler)
import task_check    # noqa: E402
import task_model    # noqa: E402
import task_pack     # noqa: E402
import task_pair     # noqa: E402

DATA = os.path.join(HERE, "..", "实操测试数据")
COORD = "/dev/cu.usbserial-COORD"
UNIT = {"A": "/dev/cu.usbmodem-A", "B": "/dev/cu.usbmodem-B"}
FORBIDDEN = {"/dev/cu.usbmodem-X"}

CONTRACT_VALUE_DEPTH = 4      # task_check.MAX_DEPTH == runner._MAX_DEPTH == S2_LIM_DEPTH
MAX_ARGS = 8                  # task_check.MAX_ARGS == S2_MAX_ARGS
MAX_ITEMS = 64
PAYLOAD_MAX_BYTES = 240       # T-17a: the console line cap, so the payload cap too
TID0 = 9001                   # one task id per boundary case


def value_depth(v):
    """Number of container levels in a value (a scalar is 0).

    This is the quantity `value_ok(o, 0)` / `check_value(v, depth=0)` /
    `runner._ok(v, 0)` all bound: a container at depth >= 4 is refused.
    """
    if isinstance(v, (list, tuple)):
        return 1 + max([value_depth(x) for x in v] or [0])
    return 0


def bound_of_value_depth(d):
    """`mp_depth <= 2*d + 1` for every value of container depth d (module doc)."""
    return 2 * d + 1


def legal(args, expect):
    """True when the contract (value rules only) accepts this (args, expect)."""
    return (isinstance(args, (list, tuple))
            and len(args) <= MAX_ARGS
            and all(value_depth(a) <= CONTRACT_VALUE_DEPTH for a in args)
            and value_depth(expect) <= CONTRACT_VALUE_DEPTH)


def payload_bytes(args, expect):
    return len(repr((tuple(args), expect)).encode("utf-8"))


def payload_depth(args, expect):
    return s216_depth.payload_depth(args, expect)


def max_legal_payload_depth():
    """The model's (lower-bound) depth of the deepest legal payload: 12."""
    deepest_expect = [[[[0, 0], [0, 0]], [0, 0]], 0]        # 4 containers, 9 nodes
    deepest_arg = [[[[0, 0], [0, 0]], [[0, 0], [0, 0]]],
                   [[[0, 0], [0, 0]], [[0, 0], [0, 0]]]]
    a = payload_depth([deepest_arg], 0)
    b = payload_depth([], deepest_expect)
    return max(a, b)


def value_shapes(depth):
    """Canonical shapes of exactly `depth` container levels.

    Each level is a list or a tuple with 0, 1 or 2 items; both items are the
    same lower shape.  That covers the deepest tree: depth is set by the
    deepest branch and the node cost of a level by its kind and arity, so a
    second, different child cannot make the tree deeper.  More than two items
    only reuses the same `testlist_comp` node (S2-20 measured this).
    """
    if depth == 0:
        return [0]
    out = []
    below = value_shapes(depth - 1)
    for kind in (list, tuple):
        out.append(kind())
        for v in below:
            out.append(kind([v]))
            out.append(kind([v, v]))
    return out


def legal_payloads(max_depth=CONTRACT_VALUE_DEPTH):
    """Every canonical legal payload shape, one arm deep at a time.

    -> [(args, expect, arm), ...]; `arm` is "args" or "expect".  An argument
    travels inside the args tuple, so its shape is `[shape]`; the expect arm is
    the shape itself.
    """
    out = []
    for d in range(1, max_depth + 1):
        for v in value_shapes(d):
            out.append(([v], 0, "args"))
            out.append(([], v, "expect"))
    return out


# The real parse tree, measured with the v1.29.0 parser over every canonical
# legal payload shape (`s220_tree_depth.py --legal`, S2-27 report: 1128
# payloads, 564 shapes x 2 arms).  Deepest = 13, this args-side payload (one
# argument, four container levels, two items at every level); the model says 12
# on it -- the model under-counts by one node on a wide chain.
DEEPEST_MEASURED = 13
DEEPEST_MEASURED_PAYLOAD = (
    "(([[[[0,0],[0,0]],[[0,0],[0,0]]],"
    "[[[0,0],[0,0]],[[0,0],[0,0]]]],), 0)")


def new_tree_limit():
    """`S2_TREE_DEPTH` = the deepest legal payload's measured tree depth (13)."""
    return DEEPEST_MEASURED


def will_reject(args, expect):
    """True when the board's `tree_ok` is expected to refuse this payload.

    `tree_ok` refuses a node deeper than `S2_TREE_DEPTH`, and `payload_depth`
    counts the same nodes, so the comparison is strict: a payload exactly at
    the limit is legal (the deepest legal one is the limit).
    """
    return payload_depth(args, expect) > new_tree_limit()
# ---- cases ----

def _nest(v, n):
    """`n` single-item lists around v (a cheap way to build a stack-bomb payload)."""
    for _ in range(n):
        v = [v]
    return v


def _cases():
    """-> [dict(label, args, expect, want, note, ...)] with want PASS/REJECTED."""
    # chains of two-item containers: d4 has exactly 4 value levels (S2-27)
    c1 = [1, 2]
    c2 = [c1, c1]
    c3 = [c2, c2]
    c4 = [c3, c3]
    c5 = [c4, c4]
    out = [
        # value depth 0..4: every one of these is legal by the contract.
        ("d0-scalar", [], 7, "PASS", "value depth 0"),
        ("d0-none", [], None, "PASS", "value depth 0"),
        ("d1-list", [], [1, 2], "PASS", "value depth 1"),
        ("d2-list", [], [[1, 2], [3]], "PASS", "value depth 2"),
        ("d3-list", [], [[[1, 2], [3]]], "PASS",
         "value depth 3; payload depth 8 = the old limit's first refusal"),
        ("d4-list", [], [[[[1, 2], [3]]]], "PASS",
         "value depth 4; payload depth 8 = the old limit's first refusal"),
        ("d4-widest", [], [[[[0, 0], [0, 0]], [0, 0]], 0], "PASS",
         "value depth 4 with two-item containers at every level: payload 10"),
        ("d4-empty-last", [], [[[[], 1], 2], 3], "PASS",
         "the empty container sits at level 4"),
        ("d4-tuple-chain", [], ((((1,),),),), "PASS",
         "4 nested tuples; the parser folds them into one const_object"),
        ("d4-mixed", [], [[([1, 2],)], 3], "PASS", "list and tuple mixed"),
        ("single-elem-tuple", [], ([1],), "PASS", "one-item tuple"),
        ("tuple-pair", [(1, 2)], (3, (4, 5)), "PASS", "tuples in args and expect"),
        # S2-27: each argument gets its own 4 levels; the args list is not one.
        ("param-d3-first", [[[[1, 2], [3]]], 0, 0, 0, 0, 0, 0, 0], 0, "PASS",
         "argument 1 is 3 deep (S2-20's argument-side maximum)"),
        ("param-d4-first", [c4, 0, 0, 0, 0, 0, 0, 0], 0, "PASS",
         "argument 1 is 4 deep: legal since S2-27"),
        ("param-d4-eighth", [0, 0, 0, 0, 0, 0, 0, c4], 0, "PASS",
         "argument 8 is 4 deep: legal since S2-27"),
        ("param-d2", [[[1, 2]]], 0, "PASS",
         "argument 1 is 2 deep: the args list is not a level (S2-27)"),
        ("param-d4-expect-d4", [c4], c4, "PASS",
         "4 deep on both arms: the deepest legal payload (tree 13)"),
        # The pin for the new tree limit: this one is value-illegal (depth 5) and
        # its real parse tree is 14 -- exactly one level past the limit, so it
        # must stop at `S3 tree check`, not at `S6 src exec`.  Legal payloads
        # reach 13 (`param-d4-*`), so 13 is both reachable and sufficient.
        ("tree14-one-more", [[c4]], 0, "REJECTED",
         "value depth 5 in argument 1, real tree depth 14: S3, not S6"),
        ("args9", [0] * (MAX_ARGS + 1), 0, "REJECTED",
         "nine arguments: the args arm's item limit, not a depth rule"),
        # 64 items at one level (the contract's item cap).
        ("items64-expect", [], [0] * MAX_ITEMS, "PASS", "64 items in expect"),
        ("items64-arg", [[0] * MAX_ITEMS], 0, "PASS", "64 items in one argument"),
        # value depth 5: refused.  Narrow chains stay under the tree limit, so
        # value_ok() is the gate; wide ones are also past the tree limit.
        ("d5-narrow-expect", [], [[[[[1]]]]], "REJECTED",
         "value depth 5, payload 7: refused by value_ok, not tree_ok"),
        ("d5-narrow-args", [[[[[[1]]]]]], 0, "REJECTED",
         "value depth 5 in an argument: under the tree limit, refused by "
         "value_ok"),
        ("param-d5-first", [c5, 0, 0, 0, 0, 0, 0, 0], 0, "REJECTED",
         "argument 1 is 5 deep and wide: past the tree limit, so tree_ok first"),
        ("param-d5-eighth", [0, 0, 0, 0, 0, 0, 0, c5], 0, "REJECTED",
         "argument 8 is 5 deep and wide: past the tree limit, so tree_ok first"),
        ("d5-eighth-arg", [0, 0, 0, 0, 0, 0, 0, [[[[[1]]]]]], 0, "REJECTED",
         "value depth 5 at argument 8: refused by value_ok, not tree_ok"),
        ("d5-wide-expect", [], [[[[[1, 2], [3]]]]], "REJECTED",
         "value depth 5, payload 9: still under the tree limit, value_ok refuses"),
        ("d5-tuple-expect", [], (((((1,),),),),), "REJECTED",
         "value depth 5 as nested tuples: folds into one const_object, and the "
         "const branch's value check refuses it"),
        ("d60-narrow", [], _nest(0, 60), "REJECTED",
         "60 nested brackets in a 121 B payload: the limit must refuse it at S3"),
    ]
    return [dict(label=lab, args=args, expect=expect, want=want, note=note,
                 value_depth=value_depth(expect),
                 arg_value_depth=max([value_depth(a) for a in args] or [0]),
                 payload_depth=payload_depth(args, expect),
                 payload_bytes=payload_bytes(args, expect))
            for lab, args, expect, want, note in out]


CASES = _cases()


def make_task(case, tid):
    """One task whose first def returns the expected value, so PASS == it ran."""
    src = "def f(*a):\n    return %r\n" % (case["expect"],)
    return dict(task_id=tid, entry="f", src=src,
                cases=[dict(case_id=0, args=case["args"],
                            expect=case["expect"])])


def host_rows():
    """task_check and the model for every case (no board, no serial port)."""
    rows = []
    for i, case in enumerate(CASES):
        task = make_task(case, TID0 + i)
        why = task_check.check(task)
        model = s214_run.model_view(task, task["cases"][0])
        rows.append(dict(case, task_id=task["task_id"],
                         task_check=("REJECTED" if why else "OK"),
                         task_check_reasons=why,
                         model_verdict=model["model_verdict"],
                         model_va=model["va"], model_vb=model["vb"],
                         model_sha=model["model_got_sha"]))
        print("%-18s vd=%-2d pd=%-2d %3dB check=%-8s model=%-8s want=%-8s%s"
              % (case["label"], case["value_depth"], case["payload_depth"],
                 case["payload_bytes"], rows[-1]["task_check"],
                 rows[-1]["model_verdict"], case["want"],
                 "" if agree(rows[-1], "model_verdict") else "  <-- MISMATCH"),
              flush=True)
    return rows


def agree(row, key):
    """task_check, `key` and the case's own declaration all say the same thing."""
    want = row["want"]
    return (row["task_check"] == ("OK" if want == "PASS" else "REJECTED")
            and row[key] == want)


def live_rows(unit="A", limit=0, gap=0.15):
    """Run every case over the wire; both boards answer, the coordinator pairs.

    `task_check` is deliberately *not* consulted before sending: a payload the
    contract refuses still has to reach the board, because the ticket asks what
    the board does with it.  The verdict comes from the pair rule (MTX); unit
    A's own console gives the S1..S8 stage.
    """
    import time
    import s210_live as L

    link = L.Link(COORD)
    runner = L.Runner(link, {}, verbose=False)
    console = _Console(UNIT[unit])
    rows = []
    try:
        link.drain(0.5)
        console.drain(0.3)
        if not console.wait_ready():
            raise SystemExit("unit %s did not report ready after the port opened"
                             % unit)
        console.lines = []
        if not runner.select_target("X"):
            raise SystemExit("coordinator did not answer MTT|X")
        for i, case in enumerate(CASES):
            if limit and i >= limit:
                break
            task = make_task(case, TID0 + i)
            run = task_pair.run_id(task["src"])
            task["run"] = run
            src_frames, case_frames = L.split_frames(task_pack.pack_task(task))
            console.lines = []
            for f in src_frames:
                runner.link.send(f)
                time.sleep(gap)
            got = runner.run_case(task["task_id"], 0, case_frames[0][1],
                                  "boundary", run, prelude=src_frames)
            console.drain(1.5)
            row = dict(case, task_id=task["task_id"], final=got["final"],
                       va=got["va"], vb=got["vb"], got_sha=got["got_sha"],
                       seq=got["bb_seq"], unlogged=got["unlogged"],
                       board_stage=_last_stage(console.lines))
            rows.append(row)
            print("%-18s vd=%-2d pd=%-2d board=%-9s va=%-9s vb=%-9s stage=%s%s"
                  % (case["label"], case["value_depth"],
                     case["payload_depth"], row["final"], row["va"],
                     row["vb"], row["board_stage"] or "-",
                     "" if row["final"] == case["want"] else "  <-- MISMATCH"),
                  flush=True)
    finally:
        console.close()
        link.close()
    return rows


def _last_stage(lines):
    last = None
    for ln in lines:
        if "s2task:" in ln:
            last = ln.split("s2task:")[-1].strip()
    return last


class _Console(object):
    """Unit A's own USB console, so the S1..S8 stage of a refusal is visible."""

    def __init__(self, port):
        if port in FORBIDDEN or port not in set(UNIT.values()):
            raise SystemExit("refusing port %s" % port)
        self.port = port
        self.ser = None
        self.lines = []
        self._open()

    def _open(self):
        """Open, then release the auto-reset lines and wait for the banner.

        Opening the port asserts DTR and RTS and on these boards that is the
        auto-reset circuit (DTR -> GPIO0, RTS -> EN): the unit whose console we
        watch is held in reset and never answers, while the other unit answers
        normally.  S2-27's first old-firmware run looked exactly like that
        (`va=-` on every case, B PASS/REJECTED as expected).  The open still
        pulses a reset on unit A (ESP32-S3 native USB, so the port also
        re-enumerates for a couple of seconds), which is why the caller waits
        for `MPYBOOT|...ready=1` and why `drain()` reopens after a disconnect.
        """
        import serial
        import time
        last = None
        for _ in range(5):
            try:
                self.ser = serial.Serial(self.port, 115200, timeout=0.05)
                break
            except Exception as exc:               # re-enumeration in flight
                last = exc
                time.sleep(1.0)
        else:
            raise SystemExit("cannot open %s: %s" % (self.port, last))
        self.ser.setDTR(False)
        self.ser.setRTS(False)

    def wait_ready(self, seconds=25):
        """The open pulses reset: wait until the unit says its runner is up."""
        import time
        end = time.time() + seconds
        while time.time() < end:
            self.drain(0.25)
            if any("MPYBOOT|" in ln and "ready=1" in ln for ln in self.lines):
                self.drain(1.0)                     # let the lanes settle
                return True
        return False

    def drain(self, seconds):
        import time
        end = time.time() + seconds
        while time.time() < end:
            try:
                raw = self.ser.readline()
            except Exception:                      # native USB re-enumerating
                try:
                    self.ser.close()
                except Exception:
                    pass
                time.sleep(0.5)
                self._open()
                continue
            if raw:
                text = raw.decode("ascii", "replace").rstrip()
                if text:
                    self.lines.append(text)

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass


def summarize(rows, key="final"):
    ok = [r for r in rows if r[key] == r["want"]]
    bad = [r for r in rows if r[key] != r["want"]]
    return dict(cases=len(rows), agree=len(ok), disagree=len(bad),
                disagreeing=[r["label"] for r in bad])


def main(argv=None):
    ap = argparse.ArgumentParser(description="S2-20 payload tree-depth boundary set")
    ap.add_argument("--calc", action="store_true", help="the arithmetic only")
    ap.add_argument("--host", action="store_true", help="task_check + model")
    ap.add_argument("--live", action="store_true", help="the board run")
    ap.add_argument("--unit", default="A", choices=sorted(UNIT),
                    help="whose console is read for the stage (A|B)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--gap", type=float, default=0.15)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    if args.calc:
        print(json.dumps(dict(
            contract_value_depth=CONTRACT_VALUE_DEPTH,
            bound_mp_depth_of_expect=bound_of_value_depth(CONTRACT_VALUE_DEPTH),
            args_tuple_depth_bound=2 + bound_of_value_depth(3),
            deepest_legal_payload_depth=max_legal_payload_depth(),
            deepest_measured=DEEPEST_MEASURED,
            deepest_measured_payload=DEEPEST_MEASURED_PAYLOAD,
            old_tree_limit=8,
            old_accepted_payload_depth=7,
            new_tree_limit=new_tree_limit(),
            cases=[dict(label=c["label"], value_depth=c["value_depth"],
                        payload_depth=c["payload_depth"],
                        payload_bytes=c["payload_bytes"], want=c["want"],
                        tree_gate=will_reject(c["args"], c["expect"]))
                   for c in CASES]), indent=1))
        return 0

    if args.host:
        rows = host_rows()
        out = args.out or os.path.join(DATA, "S2-20-host.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1, sort_keys=True)
        print(json.dumps(summarize(rows, "model_verdict"), indent=1))
        return 0 if all(agree(r, "model_verdict") for r in rows) else 1

    if args.live:
        rows = live_rows(args.unit, args.limit, args.gap)
        out = args.out or os.path.join(DATA, "S2-20-boundary.jsonl")
        with open(out, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, sort_keys=True) + "\n")
        print(json.dumps(summarize(rows), indent=1))
        return 0 if all(r["final"] == r["want"] for r in rows) else 1

    ap.error("pick --calc / --host / --live")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
