#!/usr/bin/env python3
"""bb_dump -- fetch records from the card, holes and all.

    python3 bb_dump.py --from 0 --n 500 --out /tmp/bb.dump
    python3 bb_dump.py --from 0 --all --out ../实操测试数据/S2-06-card-full.dump

S2-03 dumped through the same lossy broadcast and then wrote down whatever had
landed: 353 records arrived as a shower of holes, and only ten of them could be
verified afterwards.  This tool does not stop at "what landed".  It asks for a
range in chunks (a short dump loses fewer fragments and a lost BBX only costs
one chunk), verifies every record on its own bytes, asks again for the seqs
that are missing -- the board's ``BBQ|<seq>|1`` is exactly one record -- and if
a seq still is not there after --tries it is *printed* and the exit code is 4.
Nothing is skipped quietly.

Requests keep the coordinator's 8 frames/s forwarding budget (bb_fetch.REQ_GAP_S);
the budget is not the thing to raise when the read is lossy.
"""
import argparse
import os
import select
import sys
import termios
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bb_fetch as F      # noqa: E402

ALLOWED = {
    "/dev/cu.usbserial-COORD",
    "/dev/cu.usbmodem-A",
    "/dev/cu.usbmodem-B",
}
FORBIDDEN = {"/dev/cu.usbmodem-X"}


def configure(fd, baud):
    speed = getattr(termios, "B%d" % baud)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0
    attrs[1] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0
    attrs[4] = speed
    attrs[5] = speed
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


class Link:
    def __init__(self, port, baud=115200):
        if port in FORBIDDEN or port not in ALLOWED:
            raise SystemExit("refusing port %s" % port)
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        configure(self.fd, baud)
        self.buf = b""

    def write(self, data):
        view = memoryview(data)
        deadline = time.monotonic() + 30.0
        while view:
            try:
                n = os.write(self.fd, view)
                view = view[n:]
            except BlockingIOError:
                r, _, _ = select.select([self.fd], [], [], 0.05)
                if r:
                    try:
                        self.buf += os.read(self.fd, 4096)
                    except BlockingIOError:
                        pass
                if time.monotonic() > deadline:
                    raise TimeoutError("serial write stalled for 30 s")

    def read_lines(self):
        out = []
        while True:
            r, _, _ = select.select([self.fd], [], [], 0)
            if not r:
                break
            try:
                chunk = os.read(self.fd, 4096)
            except BlockingIOError:
                break
            if not chunk:
                break
            self.buf += chunk
        while b"\n" in self.buf:
            line, self.buf = self.buf.split(b"\n", 1)
            out.append(line.decode("utf-8", "replace"))
        return out

    def close(self):
        os.close(self.fd)


def query_status(link, timeout=4.0):
    """BBQ|0|0 -> BBS|<next seq>|... : how far the chain has got."""
    link.write(b"BBQ|0|0\n")
    t_end = time.monotonic() + timeout
    while time.monotonic() < t_end:
        for line in link.read_lines():
            if line.startswith("BBS|"):
                try:
                    return int(line.split("|")[1])
                except (ValueError, IndexError):
                    return None
        time.sleep(0.02)
    return None



def fetch_all(link, frm, n, chunk=100, tries=F.MAX_TRIES, quiet=True,
              first=None, drain_s=None):
    """The whole dump through one ``Assembler``.  -> (records, missing,
    reasons, stats).

    Two things this does that a loop of plain ``fetch()`` calls cannot, and
    both of them are the S2-29 §8.1 defect:

    * one assembler for the run, so a reply that lands after its own chunk --
      the card answers about 2.08 s after the request -- is still kept;
    * after the last chunk, one more listen for the reply still in flight
      before the run declares what is missing.

    A seq that a chunk reported missing is asked about once more against the
    shared assembler before the next request goes out, so a late reply turns
    into a record instead of a duplicate request.
    """
    asm = F.Assembler()
    records, reasons = {}, {}
    pending = set()
    requests = 0
    first_s = first
    t0 = time.monotonic()

    def harvest():
        for s in sorted(pending):
            raw, why = asm.raw(s)
            if raw is None:
                reasons[s] = why
            else:
                records[s] = raw
                reasons.pop(s, None)
        pending.difference_update(records)

    a = frm
    while a < frm + n:
        b = min(a + chunk, frm + n)
        harvest()
        res = F.fetch(link, a, b - a, tries=tries, quiet=True, asm=asm,
                      first=first_s)
        records.update(res["records"])
        pending.update(res["missing"])
        for s in res["missing"]:
            reasons[s] = res["reasons"][s]
        requests += res["stats"]["requests"]
        first_s = res["stats"].get("first_s", first_s)
        if not quiet:
            print("# %6.1f s  seq %d..%d: %d/%d, first pass %d holes, "
                  "repaired %d, requests %d"
                  % (time.monotonic() - t0, a, b - 1, len(res["records"]),
                     b - a, res["stats"]["first_pass_missing"],
                     res["stats"]["recovered"], res["stats"]["requests"]),
                  flush=True)
        a = b

    if pending:
        listened = F.FIRST_S if drain_s is None else drain_s
        taken = F.drain(link, asm, listened)
        if not quiet:
            print("# late listen %.1f s after the last chunk: %d fragments"
                  % (listened, taken), flush=True)
        harvest()

    missing = sorted(pending)
    stats = dict(requests=requests, first_s=first_s,
                 seconds=time.monotonic() - t0)
    return records, missing, reasons, stats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/cu.usbserial-COORD")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--from", dest="frm", type=int, default=0)
    ap.add_argument("--n", type=int, default=500)
    ap.add_argument("--all", action="store_true",
                    help="to the end of the chain (asks BBQ|0|0)")
    ap.add_argument("--chunk", type=int, default=100,
                    help="records per request")
    ap.add_argument("--tries", type=int, default=F.MAX_TRIES,
                    help="requests per record before it is reported")
    ap.add_argument("--first", type=float, default=None,
                    help="seconds to wait for the first fragment of a request "
                         "(default: seed %.1f s, then learned from the replies)"
                         % F.FIRST_S)
    ap.add_argument("--drain", type=float, default=None,
                    help="seconds to listen for a reply still in flight when "
                         "the last chunk ended with holes (default %.1f s)"
                         % F.FIRST_S)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    link = Link(args.port, args.baud)
    t0 = time.monotonic()
    records, missing, reasons = {}, [], {}
    total_requests = 0
    try:
        if args.all:
            # S2-11: the first request after opening the port can be lost (the
            # console is still starting its reader).  Retry rather than tell
            # the operator the coordinator is dead -- measured twice on
            # 2026-11-29 right after a 120 s ping.
            end = None
            for _ in range(4):
                end = query_status(link)
                if end is not None:
                    break
                time.sleep(0.6)
            if end is None:
                print("no BBS reply after 4 tries: is the coordinator reading?",
                      file=sys.stderr)
                return 5
            n = max(0, end - args.frm)
        else:
            n = args.n
        print("# from %d, %d records, chunk %d, tries %d"
              % (args.frm, n, args.chunk, args.tries), flush=True)
        records, missing, reasons, stats = fetch_all(
            link, args.frm, n, chunk=args.chunk, tries=args.tries,
            quiet=False, first=args.first, drain_s=args.drain)
        total_requests = stats["requests"]
    finally:
        link.close()

    F.emit_dump(args.out, records)
    dt = time.monotonic() - t0
    print("# wrote %s: %d records, %d bytes of record data, %.1f s, "
          "%.1f records/s" % (args.out, len(records),
                              sum(len(v) for v in records.values()), dt,
                              len(records) / dt if dt else 0))
    print("# requests %d, missing %d" % (total_requests, len(missing)))
    if missing:
        head = ", ".join(str(s) for s in missing[:40])
        print("# MISSING seqs: %s%s"
              % (head, "" if len(missing) <= 40 else " ..."))
        for s in missing[:5]:
            print("#   seq %d: %s" % (s, reasons.get(s)))
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
