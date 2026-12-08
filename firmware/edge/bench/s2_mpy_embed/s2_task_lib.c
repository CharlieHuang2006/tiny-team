/* s2_task_lib -- see s2_task_lib.h.  No esp-idf, no malloc: the board's PSRAM
 * buffers are passed in, and every refusal is a named reason rather than a
 * silence (框架.md §4.1: a lost frame must be visible as REJECTED). */
#include <string.h>

#include "s2_task_lib.h"

/* ---- sha256 (FIPS 180-4) ------------------------------------------------ */

static const uint32_t K[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u,
    0x923f82a4u, 0xab1c5ed5u, 0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u,
    0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u, 0xe49b69c1u, 0xefbe4786u,
    0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u,
    0x06ca6351u, 0x14292967u, 0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u,
    0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u, 0xa2bfe8a1u, 0xa81a664bu,
    0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au,
    0x5b9cca4fu, 0x682e6ff3u, 0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u,
    0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
};

#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha256_block(uint32_t h[8], const uint8_t *p)
{
    uint32_t w[64];
    uint32_t a, b, c, d, e, f, g, hh;
    int      i;

    for (i = 0; i < 16; i++) {
        w[i] = ((uint32_t)p[i * 4] << 24) | ((uint32_t)p[i * 4 + 1] << 16) |
               ((uint32_t)p[i * 4 + 2] << 8) | (uint32_t)p[i * 4 + 3];
    }
    for (i = 16; i < 64; i++) {
        uint32_t s0 = ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    a = h[0]; b = h[1]; c = h[2]; d = h[3];
    e = h[4]; f = h[5]; g = h[6]; hh = h[7];
    for (i = 0; i < 64; i++) {
        uint32_t S1 = ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25);
        uint32_t ch = (e & f) ^ (~e & g);
        uint32_t t1 = hh + S1 + ch + K[i] + w[i];
        uint32_t S0 = ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22);
        uint32_t mj = (a & b) ^ (a & c) ^ (b & c);
        uint32_t t2 = S0 + mj;
        hh = g; g = f; f = e; e = d + t1;
        d = c; c = b; b = a; a = t1 + t2;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d;
    h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
}

void st_sha256(const uint8_t *data, size_t len, uint8_t out[32])
{
    uint32_t h[8] = { 0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
                      0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u };
    uint8_t  tail[128];
    size_t   full = len / 64;
    size_t   rest = len % 64;
    size_t   i;

    for (i = 0; i < full; i++) {
        sha256_block(h, data + i * 64);
    }
    memset(tail, 0, sizeof(tail));
    if (rest) {
        memcpy(tail, data + full * 64, rest);
    }
    tail[rest] = 0x80;
    {
        size_t   total = (rest + 1 + 8 <= 64) ? 64 : 128;
        uint64_t bits = (uint64_t)len * 8u;

        for (i = 0; i < 8; i++) {
            tail[total - 1 - i] = (uint8_t)(bits >> (8 * i));
        }
        for (i = 0; i < total; i += 64) {
            sha256_block(h, tail + i);
        }
    }
    for (i = 0; i < 8; i++) {
        out[i * 4]     = (uint8_t)(h[i] >> 24);
        out[i * 4 + 1] = (uint8_t)(h[i] >> 16);
        out[i * 4 + 2] = (uint8_t)(h[i] >> 8);
        out[i * 4 + 3] = (uint8_t)h[i];
    }
}

void st_hex(const uint8_t *in, size_t len, char *out)
{
    static const char H[] = "0123456789abcdef";
    size_t            i;

    for (i = 0; i < len; i++) {
        out[i * 2]     = H[in[i] >> 4];
        out[i * 2 + 1] = H[in[i] & 0x0f];
    }
    out[len * 2] = '\0';
}


/* ---- base64 (standard alphabet, strict) --------------------------------- */

static int b64_val(char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

/* Decodes a whole base64 field.  Returns bytes written, or -1.  A field with
 * a stray CR (S2-06 lost a dump to one) or any non-alphabet byte is refused
 * rather than skipped. */
static int b64_decode(const char *s, int n, uint8_t *out, int cap)
{
    int acc = 0, bits = 0, w = 0, pad = 0, i;

    if (n <= 0 || n % 4 != 0) {
        return -1;
    }
    for (i = 0; i < n; i++) {
        int v;

        if (s[i] == '=') {
            pad++;
            if (i < n - 2) {
                return -1;
            }
            continue;
        }
        if (pad) {
            return -1;
        }
        v = b64_val(s[i]);
        if (v < 0) {
            return -1;
        }
        acc = (acc << 6) | v;
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            if (w >= cap) {
                return -1;
            }
            out[w++] = (uint8_t)((acc >> bits) & 0xff);
        }
    }
    return w;
}

/* ---- frame splitting ---------------------------------------------------- */

typedef struct {
    const char *p;
    int         n;
} field_t;

static int split(const char *line, int len, field_t *f, int max)
{
    int nf = 0, start = 0, i;

    for (i = 0; i <= len; i++) {
        if (i == len || line[i] == '|') {
            if (nf == max) {
                return -1;
            }
            f[nf].p = line + start;
            f[nf].n = i - start;
            nf++;
            start = i + 1;
        }
    }
    return nf;
}

static int to_int(const field_t *f, int *out)
{
    int i, v = 0;

    if (f->n <= 0 || f->n > 9) {
        return -1;
    }
    for (i = 0; i < f->n; i++) {
        if (f->p[i] < '0' || f->p[i] > '9') {
            return -1;
        }
        v = v * 10 + (f->p[i] - '0');
    }
    *out = v;
    return 0;
}

static int is_hex16(const field_t *f)
{
    int i;

    if (f->n != 16) {
        return 0;
    }
    for (i = 0; i < 16; i++) {
        char c = f->p[i];

        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
            return 0;
        }
    }
    return 1;
}

static int is_hex64(const field_t *f)
{
    int i;

    if (f->n != 64) {
        return 0;
    }
    for (i = 0; i < 64; i++) {
        char c = f->p[i];

        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
            return 0;
        }
    }
    return 1;
}

static int mask_set(uint32_t *mask, int i)
{
    uint32_t bit = 1u << (i & 31);

    if (mask[i >> 5] & bit) {
        return 0;            /* duplicate shard: counted once */
    }
    mask[i >> 5] |= bit;
    return 1;
}

static int mask_full(const uint32_t *mask, int n)
{
    int i;

    for (i = 0; i < n; i++) {
        if (!(mask[i >> 5] & (1u << (i & 31)))) {
            return 0;
        }
    }
    return 1;
}

void st_init(st_asm_t *a, uint8_t *src, int src_cap, uint8_t *pay, int pay_cap)
{
    memset(a, 0, sizeof(*a));
    a->src = src;
    a->pay = pay;
    (void)src_cap;
    (void)pay_cap;
}

void st_case_reset(st_asm_t *a)
{
    a->have_case = 0;
    a->cid = 0;
    a->clen = 0;
    a->pay_nfrag = 0;
    a->pay_len = 0;
    a->csha[0] = '\0';
    memset(a->pay_mask, 0, sizeof(a->pay_mask));
}

int st_src(const st_asm_t *a, const uint8_t **buf, int *len)
{
    if (!a->have_src_hdr || a->src_len != a->slen ||
        !mask_full(a->src_mask, a->src_nfrag)) {
        return -1;
    }
    *buf = a->src;
    *len = a->src_len;
    return 0;
}

int st_payload(const st_asm_t *a, const uint8_t **buf, int *len)
{
    if (!a->have_case || a->pay_len != a->clen ||
        !mask_full(a->pay_mask, a->pay_nfrag)) {
        return -1;
    }
    *buf = a->pay;
    *len = a->pay_len;
    return 0;
}

static int shard_into(const field_t *frag, int i, int n, uint8_t *dst, int cap,
                      int *have, uint32_t *mask)
{
    int off = i * ST_CHUNK;
    int w;

    if (i < 0 || n <= 0 || n > ST_MAX_FRAGS || i >= n) {
        return -1;
    }
    if (off + ST_CHUNK > cap) {
        return -1;
    }
    w = b64_decode(frag->p, frag->n, dst + off, cap - off);
    if (w < 0 || w > ST_CHUNK) {
        return -1;
    }
    if (!mask_set(mask, i)) {
        return 0;            /* duplicate shard: already counted */
    }
    *have += w;
    return 1;
}

st_event_t st_feed(st_asm_t *a, const char *line, int len, const char **why)
{
    field_t f[7];
    int     nf;

    *why = "none";
    /* One LF on the wire, one LF expected here; accepting the line without it
     * as well keeps the host tests byte-identical to the board's parser. */
    while (len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r')) {
        len--;
    }
    nf = split(line, len, f, 7);
    if (nf < 0) {
        *why = "too_many_fields";
        return ST_ERR;
    }
    if (nf < 4 || f[0].n != 3) {
        *why = "bad_frame";
        return ST_ERR;
    }

    if (memcmp(f[0].p, "MTU", 3) == 0) {
        int tid;

        /* S2-11 item 4: MTU may carry a fifth field, the dispatch id (16
         * lowercase hex).  The board does not use it -- identity on the card
         * is (task, case, run) and both come from the coordinator -- but it
         * must not refuse the frame that names it. */
        if ((nf != 4 && nf != 5) || to_int(&f[1], &tid) != 0 ||
            !is_hex64(&f[3]) ||
            (nf == 5 && !is_hex16(&f[4]))) {
            *why = "bad_mtu";
            return ST_ERR;
        }
        if (to_int(&f[2], &a->slen) != 0 || a->slen <= 0 ||
            a->slen > ST_SRC_MAX || a->slen > ST_MAX_FRAGS * ST_CHUNK) {
            *why = "src_too_long";
            return ST_ERR;
        }
        a->tid = tid;
        a->have_src_hdr = 1;
        memcpy(a->ssha, f[3].p, 64);
        a->ssha[64] = '\0';
        a->src_nfrag = (a->slen + ST_CHUNK - 1) / ST_CHUNK;
        a->src_len = 0;
        memset(a->src_mask, 0, sizeof(a->src_mask));
        st_case_reset(a);
        return ST_NONE;
    }

    if (memcmp(f[0].p, "MTS", 3) == 0) {
        int tid, i, n, r;

        if (nf != 5 || to_int(&f[1], &tid) != 0) {
            *why = "bad_mts";
            return ST_ERR;
        }
        if (!a->have_src_hdr || tid != a->tid) {
            *why = "mts_without_mtu";
            return ST_ERR;
        }
        if (to_int(&f[2], &i) != 0 || to_int(&f[3], &n) != 0 ||
            n != a->src_nfrag || i >= n) {
            *why = "mts_index";
            return ST_ERR;
        }
        r = shard_into(&f[4], i, n, a->src, ST_SRC_MAX, &a->src_len,
                       a->src_mask);
        if (r < 0) {
            *why = "mts_shard";
            return ST_ERR;
        }
        if (a->src_len == a->slen && mask_full(a->src_mask, a->src_nfrag)) {
            uint8_t h[32];
            char    hex[65];

            st_sha256(a->src, (size_t)a->slen, h);
            st_hex(h, 32, hex);
            if (memcmp(hex, a->ssha, 64) != 0) {
                /* Drop the header so a retry cannot be mistaken for progress;
                 * the Mac re-sends the whole task on any refusal. */
                a->have_src_hdr = 0;
                *why = "src_sha_mismatch";
                return ST_ERR;
            }
            return ST_SRC_DONE;
        }
        return ST_NONE;
    }

    if (memcmp(f[0].p, "MTC", 3) == 0) {
        int tid, cid;

        if (nf != 5 || to_int(&f[1], &tid) != 0 || to_int(&f[2], &cid) != 0 ||
            !is_hex64(&f[4])) {
            *why = "bad_mtc";
            return ST_ERR;
        }
        if (!a->have_src_hdr || tid != a->tid) {
            *why = "mtc_without_mtu";
            return ST_ERR;
        }
        st_case_reset(a);
        if (to_int(&f[3], &a->clen) != 0 || a->clen <= 0 ||
            a->clen > ST_PAY_MAX) {
            *why = "payload_too_long";
            return ST_ERR;
        }
        a->have_case = 1;
        a->cid = cid;
        memcpy(a->csha, f[4].p, 64);
        a->csha[64] = '\0';
        a->pay_nfrag = (a->clen + ST_CHUNK - 1) / ST_CHUNK;
        return ST_NONE;
    }

    if (memcmp(f[0].p, "MCS", 3) == 0) {
        int tid, cid, i, n, r;

        if (nf != 6 || to_int(&f[1], &tid) != 0 || to_int(&f[2], &cid) != 0) {
            *why = "bad_mcs";
            return ST_ERR;
        }
        if (!a->have_case || cid != a->cid) {
            *why = "mcs_without_mtc";
            return ST_ERR;
        }
        if (to_int(&f[3], &i) != 0 || to_int(&f[4], &n) != 0 ||
            n != a->pay_nfrag || i >= n) {
            *why = "mcs_index";
            return ST_ERR;
        }
        r = shard_into(&f[5], i, n, a->pay, ST_PAY_MAX, &a->pay_len,
                       a->pay_mask);
        if (r < 0) {
            *why = "mcs_shard";
            return ST_ERR;
        }
        if (a->pay_len == a->clen && mask_full(a->pay_mask, a->pay_nfrag)) {
            uint8_t h[32];
            char    hex[65];

            st_sha256(a->pay, (size_t)a->clen, h);
            st_hex(h, 32, hex);
            if (memcmp(hex, a->csha, 64) != 0) {
                st_case_reset(a);
                *why = "payload_sha_mismatch";
                return ST_ERR;
            }
            return ST_CASE_DONE;
        }
        return ST_NONE;
    }

    *why = "unknown_frame";
    return ST_ERR;
}
