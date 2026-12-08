/*
 * judge -- the board half of the answer-card judge.
 *
 * judge_lib.c owns every byte of the wire and of the card library format; it
 * is platform-free and tested on the Mac.  This file owns only what a board
 * has: a queue, two PSRAM buffers, the FatFs card (B) and the radio.
 *
 * Roles, and why they are not symmetric:
 *
 *   B (unit 'B', the board with the card) accepts ASU| from the Mac, checks
 *     the assembled image against the sha the header promised, writes it to
 *     /usb/s2/ans/ans.bin + ans.man, and judges ASQ|/AS1| against it.
 *
 *   A (unit 'A', no card) accepts only ASS| -- which only B originates and
 *     only the coordinator relays -- assembles it in PSRAM, checks the whole
 *     bank digest, and only then starts judging.  An ASU reaching A is a
 *     spoof and is refused: that is ruling 5 as code, not as a promise.
 *
 * Everything the judge says goes uplink as one line (ASR/ASM/ASUOK/ASYOK/ASE/
 * ASL/ASV).  B also hands its own verdict to the black-box lane, so the number
 * of records is the number of judgements and each record's payload is the
 * reply itself.
 */
#pragma once

/* Start the task.  Safe to call before the card is mounted: on B the task
 * waits for the stick itself. */
void judge_start(char unit);

/* Hand one line that starts with "AS" to the judge.  -> 1 taken, 0 refused
 * (unknown prefix, queue full, or an AS* frame this unit must not see). */
int judge_post(const char *line, int len);
