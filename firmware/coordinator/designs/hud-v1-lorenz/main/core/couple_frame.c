#include <math.h>
#include <string.h>

#include "couple_frame.h"

uint16_t cframe_crc16(const uint8_t *p, int n)
{
    uint16_t crc = 0xFFFFu;

    for (int i = 0; i < n; i++) {
        crc ^= (uint16_t)p[i] << 8;

        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x1021u)
                                  : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

void cframe_encode(const cframe_t *f, uint8_t out[CFRAME_LEN])
{
    out[0] = CFRAME_MAGIC;
    out[1] = f->seq;

    /* memcpy, not a union cast: a union pun through a float* is undefined
     * behaviour and one of the compilers here is set to -Werror. */
    memcpy(&out[2], &f->s.x, 4);
    memcpy(&out[6], &f->s.y, 4);
    memcpy(&out[10], &f->s.z, 4);

    const uint16_t crc = cframe_crc16(out, 14);

    out[14] = (uint8_t)(crc & 0xFFu);
    out[15] = (uint8_t)(crc >> 8);
}

int cframe_state_finite(const lz_state_f_t *s)
{
    return isfinite(s->x) && isfinite(s->y) && isfinite(s->z);
}

int cframe_decode(const uint8_t in[CFRAME_LEN], cframe_t *f)
{
    if (in[0] != CFRAME_MAGIC) {
        return 0;
    }

    const uint16_t want = (uint16_t)((uint16_t)in[14] | ((uint16_t)in[15] << 8));
    const uint16_t got  = cframe_crc16(in, 14);

    if (want != got) {
        return 0;
    }

    /* Decode into a local first: a frame that turns out to carry a non-finite
     * state must leave the caller's last good peer untouched, or one bad frame
     * would erase a good one.
     *
     * Field-by-field on the way out, not a struct copy: cframe_t has three
     * bytes of padding after `seq`, and a struct assignment would carry
     * whatever happened to be there into the caller -- harmless in principle,
     * but it defeats any bit-exact comparison of two frames, which is exactly
     * how the host test checks that a refused frame changed nothing. */
    cframe_t t;

    memset(&t, 0, sizeof(t));
    t.seq = in[1];
    memcpy(&t.s.x, &in[2], 4);
    memcpy(&t.s.y, &in[6], 4);
    memcpy(&t.s.z, &in[10], 4);

    if (!cframe_state_finite(&t.s)) {
        return 0;
    }
    f->seq = t.seq;
    f->s   = t.s;
    return 1;
}