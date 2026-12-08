"""A card that answers late must not cost records.

S2-29 §8.1 measured the chain: a single ``BBQ|17933|1`` is answered **2.08 s**
after the request arrives (the card serves requests on its own tick), while
``bb_fetch`` used to call a request over after 1.0 s of silence and built a
fresh ``Assembler`` for every chunk of the dump.  A reply that lands after its
own request -- and worse, after its own chunk -- was thrown away, and asking
again only made the card's queue longer (S2-29 lost 516 records this way, and
``--tries 20`` did not help).

These tests drive a simulated card whose replies carry an *arrival time*, so a
late reply is late by the clock rather than by a sleep the test hopes is long
enough.
"""
import base64
import os
import random
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import bb_dump as D       # noqa: E402
import bb_fetch as F      # noqa: E402
import bb_model as M      # noqa: E402
from test_fetch import make_card   # noqa: E402  (same card builder, one copy)


class SlowLink:
    """B + coordinator + radio, where the card answers on its own tick.

    ``delay`` is the time from the request to the first fragment of its reply;
    every line of that reply is queued with that arrival time and cannot be
    read before it.  Nothing here sleeps: the caller's own waiting is what
    makes time pass, exactly like the real chain.
    """

    def __init__(self, card, delay, drop=0.0, seed=1, delays=None):
        self.recs, _ = M.parse_records(card)
        self.delay = delay
        self.delays = delays      # per-request delay, e.g. [0.2, 2.5]
        self.drop = drop
        self.rng = random.Random(seed)
        self.queue = []           # [(arrival monotonic, line)]
        self.writes = []          # [(monotonic, request line)]
        self.lost = 0
        self.requests = 0

    def write(self, data):
        text = data.decode("ascii").strip()
        now = time.monotonic()
        self.writes.append((now, text))
        if not text.startswith("BBQ|"):
            return
        self.requests += 1
        delay = self.delay
        if self.delays is not None:
            delay = self.delays[min(self.requests - 1, len(self.delays) - 1)]
        frm, n = (int(x) for x in text.split("|")[1:3])
        at = now + delay
        if n == 0:
            self.queue.append((at, "BBS|%d|0|0" % len(self.recs)))
            return
        sent = 0
        for r in self.recs[frm:frm + n]:
            sent += 1
            raw = r["raw"]
            nfrag = (len(raw) + F.CHUNK - 1) // F.CHUNK
            for i in range(nfrag):
                blob = raw[i * F.CHUNK:(i + 1) * F.CHUNK]
                if self.rng.random() < self.drop:
                    self.lost += 1
                    continue
                self.queue.append((at, "BBD|%d|%d|%d|%s"
                                   % (r["seq"], i, nfrag,
                                      base64.b64encode(blob).decode("ascii"))))
        self.queue.append((at, "BBX|%d|%d" % (frm, sent)))

    def read_lines(self):
        now = time.monotonic()
        due = [line for t, line in self.queue if t <= now]
        self.queue = [(t, line) for t, line in self.queue if t > now]
        return due


class TestLateReplies(unittest.TestCase):
    def test_the_reply_of_a_slow_card_is_waited_for(self):
        """One request, one answer: asking twice is what piles up the queue."""
        card = make_card(6)
        link = SlowLink(card, delay=1.3)
        res = F.fetch(link, 0, 6, tries=1, gap=0.0, quiet=True)
        self.assertEqual(res["missing"], [])
        self.assertEqual(res["stats"]["requests"], 1)

    def test_a_late_reply_is_kept_when_the_assembler_is_shared(self):
        """The previous chunk's reply lands during this fetch: keep it.

        ``first=0.5`` is the caller saying "do not wait that long"; the reply
        still arrives, and a shared ``Assembler`` is what turns it into a
        record instead of a lost line.
        """
        card = make_card(6)
        recs, _ = M.parse_records(card)
        asm = F.Assembler()
        link = SlowLink(card, delay=1.5)
        head = F.fetch(link, 0, 3, tries=0, gap=0.0, quiet=True,
                       asm=asm, first=0.5)
        self.assertEqual(head["missing"], [0, 1, 2])       # gave up early
        tail = F.fetch(link, 3, 3, tries=0, gap=0.0, quiet=True,
                       asm=asm, first=2.0)
        self.assertEqual(tail["missing"], [])
        # The head's reply arrived during the tail fetch; it is complete now.
        for s in range(3):
            self.assertEqual(asm.raw(s)[0], recs[s]["raw"])

    def test_without_the_shared_assembler_that_reply_never_reaches_the_dump(self):
        """The control for the test above.

        The bytes are not lost on the wire -- they land while the next fetch
        is listening -- but a dump assembled from the two fetches' ``records``
        never sees them, which is the 516-record hole S2-29 shipped.
        """
        card = make_card(6)
        link = SlowLink(card, delay=1.5)
        head = F.fetch(link, 0, 3, tries=0, gap=0.0, quiet=True,
                       asm=F.Assembler(), first=0.5)
        tail = F.fetch(link, 3, 3, tries=0, gap=0.0, quiet=True,
                       asm=F.Assembler(), first=2.0)
        self.assertEqual(head["missing"], [0, 1, 2])
        self.assertEqual(tail["missing"], [])          # the late reply landed
        self.assertEqual(sorted(tail["records"]), [3, 4, 5])
        # ...while the seqs it carried are in neither result
        self.assertEqual(head["records"], {})

    def test_a_reply_that_misses_its_chunk_is_picked_up(self):
        """bb_dump: one assembler for the whole dump, and a last listen.

        The second request is answered 2.5 s late -- past every window the
        client will sit through -- so the only way its three records reach the
        dump is the shared assembler plus the listen after the last chunk.
        """
        card = make_card(6)
        link = SlowLink(card, delay=0.2, delays=[0.2, 2.5])
        records, missing, reasons, stats = D.fetch_all(
            link, 0, 6, chunk=3, tries=1)
        self.assertEqual(missing, [])
        self.assertEqual(len(reasons), 0)
        self.assertEqual(b"".join(records[s] for s in range(6)), card)

    def test_a_fast_card_pays_nothing(self):
        """0.1 s answers: still one request, still prompt (no new floor)."""
        card = make_card(40)
        link = SlowLink(card, delay=0.1)
        t0 = time.monotonic()
        res = F.fetch(link, 0, 40, gap=0.0, quiet=True)
        dt = time.monotonic() - t0
        self.assertEqual(res["missing"], [])
        self.assertEqual(res["stats"]["requests"], 1)
        self.assertLess(dt, 1.0)


if __name__ == "__main__":
    unittest.main()
