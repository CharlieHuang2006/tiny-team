#!/usr/bin/env python3
"""Ask the card for one record, three times, and print every line it answers.

Read-only probe for S2-29: the tail dump could not get 516 seqs, and asking
for them again in bulk did not help.  This prints the raw reply so the reason
(BBX only / no line / partial fragments) is evidence, not a guess.
"""
import os
import select
import sys
import termios
import time

sys.path.insert(0, "~/.cline/data/workspaces/chat/learning-loop/mini-team/Project Stage 2/2-黑盒记录/code")
import bb_dump as D  # noqa: E402

PORT = "/dev/cu.usbserial-COORD"
SEQ = int(sys.argv[1]) if len(sys.argv) > 1 else 17933

link = D.Link(PORT, 115200)
try:
    for i in range(3):
        link.write(("BBQ|%d|1\n" % SEQ).encode("ascii"))
        t0 = time.monotonic()
        seen = 0
        while time.monotonic() - t0 < 3.0:
            for line in link.read_lines():
                seen += 1
                print("%5.2f  %s" % (time.monotonic() - t0, line[:110]), flush=True)
            time.sleep(0.02)
        print("--- ask %d: %d lines" % (i + 1, seen), flush=True)
        time.sleep(0.5)
finally:
    link.close()
