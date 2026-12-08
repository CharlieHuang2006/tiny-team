/*
 * couple_frame -- the sixteen bytes that cross the wire between two boards.
 *
 * Everything else in the coupling story can be proved on one machine; this
 * cannot.  A frame that is decoded wrongly does not crash and does not print
 * a warning: it silently feeds a plausible but wrong state into the coupling
 * term, and the only symptom is a synchronisation that "almost" works.  So the
 * format is fixed, tiny, checksummed, and tested on the host for every single
 * bit flip (test_couple_frame.c F2).
 *
 * Layout (16 bytes):
 *
 *     0   magic   0xC5
 *     1   seq     wraps at 256; a skip means frames were dropped
 *     2   x       4-byte IEEE-754 single
 *     6   y       4-byte IEEE-754 single
 *    10   z       4-byte IEEE-754 single
 *    14   crc16   CRC-16/CCITT-FALSE over bytes 0..13
 *
 * Byte order is the board's own (little endian on both ESP32-S3s).  This is
 * deliberately NOT network order: both ends are the same silicon, the frame
 * lives for eighty microseconds, and a byte swap is one more place to get it
 * wrong.
 *
 * Why a sequence number and not a timestamp: the two boards do not share a
 * clock and cannot cheaply.  What the receiver needs is not when the frame was
 * sent but whether any were lost, and seq answers exactly that.  The delay is
 * measured at the system level (see couple_link.c), not per frame.
 */

#pragma once

#include <stdint.h>

#include "chaos.h"

#define CFRAME_MAGIC 0xC5u
#define CFRAME_LEN   16

typedef struct {
    uint8_t      seq;
    lz_state_f_t s;
} cframe_t;

/* CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final xor.
 * Check value for "123456789" is 0x29B1. */
uint16_t cframe_crc16(const uint8_t *p, int n);

void cframe_encode(const cframe_t *f, uint8_t out[CFRAME_LEN]);

/* Returns 1 when the frame is good, 0 otherwise.  On failure *f is untouched,
 * so a corrupt frame can never become the coupling input. */
int cframe_decode(const uint8_t in[CFRAME_LEN], cframe_t *f);

/* True when the frame carries a state the integrator can use.  A NaN or an
 * infinity here would not raise a flag on a float FPU -- it would quietly
 * poison every subsequent step, and the board would keep running and reporting
 * as if nothing happened. */
int cframe_state_finite(const lz_state_f_t *s);
