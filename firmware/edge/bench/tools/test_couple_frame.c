/*
 * test_couple_frame -- host-side self-check for the wire format.
 *
 * A frame carries the partner's state into a coupling term, so a mis-decoded
 * frame is not a visible error: it is a plausible wrong number that makes the
 * two systems "almost" synchronise.  Every check below exists because that
 * failure is silent.
 *
 *   F1  roundtrip   encode -> decode returns exactly what went in
 *   F2  single bit  all 128 single-bit corruptions are refused
 *   F3  crc vector  CRC-16/CCITT-FALSE check value 0x29B1 for "123456789"
 *   F4  finite      NaN and infinity are refused, and so is a frame that
 *                   decodes to them
 *   F5  no damage   a refused frame leaves the caller's state untouched
 *   F6  size        the frame is 16 bytes, because the link budget assumes it
 *
 * Build & run:
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I main -o /tmp/test_couple_frame \
 *      main/couple_frame.c bench/tools/test_couple_frame.c -lm
 *   /tmp/test_couple_frame
 *
 * Exit code is the number of failed checks.
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "couple_frame.h"

static int g_fail;

static void chk(const char *name, int cond)
{
    printf("  %-4s %s\n", cond ? "ok" : "FAIL", name);
    if (!cond) {
        g_fail++;
    }
}

int main(void)
{
    uint8_t  buf[CFRAME_LEN];
    cframe_t in, out;

    printf("test_couple_frame\n");

    memset(&in, 0, sizeof(in));
    in.seq = 200;
    in.s.x = -7.25f;
    in.s.y = 3.5f;
    in.s.z = 26.75f;

    cframe_encode(&in, buf);
    memset(&out, 0xAA, sizeof(out));

    chk("F1  roundtrip returns the exact state",
        cframe_decode(buf, &out) == 1 && out.seq == in.seq &&
        out.s.x == in.s.x && out.s.y == in.s.y && out.s.z == in.s.z);

    chk("F6  frame is 16 bytes", CFRAME_LEN == 16);

    /* The check value from the CRC catalogue.  Without this, a subtly wrong
     * poly still passes a roundtrip -- it just agrees with itself. */
    chk("F3  CRC matches the published check value",
        cframe_crc16((const uint8_t *)"123456789", 9) == 0x29B1u);

    /* Every single-bit corruption must be refused.  A CRC-16 catches all
     * single-bit errors by construction; the test is here because "by
     * construction" is what one says right before shipping an off-by-one in
     * the byte range. */
    int caught = 0, total = 0;

    for (int byte = 0; byte < CFRAME_LEN; byte++) {
        for (int bit = 0; bit < 8; bit++) {
            uint8_t bad[CFRAME_LEN];
            cframe_t sink;

            memcpy(bad, buf, sizeof(bad));
            bad[byte] ^= (uint8_t)(1u << bit);
            memset(&sink, 0xAA, sizeof(sink));

            total++;
            if (cframe_decode(bad, &sink) == 0) {
                caught++;
            }
        }
    }
    printf("       single-bit corruptions refused: %d/%d\n", caught, total);
    chk("F2  every single-bit corruption is refused", caught == total);

    /* Refusal must not write through.  Otherwise one corrupt frame replaces a
     * good peer state with garbage and the next coupled step integrates it. */
    {
        cframe_t keep, after;
        uint8_t  bad[CFRAME_LEN];

        memset(&keep, 0x5A, sizeof(keep));

        const int ok_before = cframe_decode(buf, &keep);

        after = keep;                  /* snapshot of the good state */

        memcpy(bad, buf, sizeof(bad));
        bad[5] ^= 0x01u;               /* corrupt one bit inside y */

        const int ok_bad = cframe_decode(bad, &keep);

        chk("F5  a refused frame leaves the state untouched",
            ok_before == 1 && ok_bad == 0 &&
            memcmp(&keep, &after, sizeof(keep)) == 0 &&
            keep.seq == in.seq && keep.s.x == in.s.x && keep.s.y == in.s.y &&
            keep.s.z == in.s.z);
    }

    /* Non-finite carries.  These would not fault on the FPU; they would spread
     * through the integrator one step at a time. */
    {
        cframe_t bad_nan = in;
        cframe_t sink;

        bad_nan.s.y = nanf("");

        uint8_t nb[CFRAME_LEN];

        cframe_encode(&bad_nan, nb);       /* encode does not judge */
        memset(&sink, 0x11, sizeof(sink));
        chk("F4  a frame decoding to NaN is refused",
            cframe_decode(nb, &sink) == 0 && sink.seq == 0x11);

        cframe_t inf = in;

        inf.s.z = INFINITY;
        cframe_encode(&inf, nb);
        chk("F4  a frame decoding to infinity is refused",
            cframe_decode(nb, &sink) == 0);

        chk("F4  cframe_state_finite agrees with isfinite",
            cframe_state_finite(&in.s) == 1 &&
            cframe_state_finite(&bad_nan.s) == 0 &&
            cframe_state_finite(&inf.s) == 0);
    }

    printf("%d failed\n", g_fail);
    return g_fail;
}