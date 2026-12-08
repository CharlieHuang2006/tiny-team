/* ledger -- see ledger.h.
 *
 * Platform-free on purpose: this file is compiled into the firmware and into
 * the host test, so the chain, the CRC convention and the record layout exist
 * exactly once.  No esp_* headers, no FreeRTOS, no stdio.
 */
#include <string.h>

#include "ledger.h"

/* ------------------------------------------------------------------------ */
/* CRC32, ISO-HDLC, the convention esp_rom_crc32_le(0, ...) produces        */
/* ------------------------------------------------------------------------ */

static uint32_t s_crc_tab[256];
static int      s_crc_tab_ready;   /* not thread-safe on purpose: the table
                                    * is idempotent, and two tasks racing to
                                    * fill it write identical bytes */

static void crc_tab_init(void)
{
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;

        for (int k = 0; k < 8; k++) {
            c = (c & 1u) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
        }
        s_crc_tab[i] = c;
    }
    s_crc_tab_ready = 1;
}

uint32_t ledger_crc(const void *buf, size_t n)
{
    const uint8_t *p = (const uint8_t *)buf;
    uint32_t       c = 0xFFFFFFFFu;

    if (!s_crc_tab_ready) {
        crc_tab_init();
    }
    for (size_t i = 0; i < n; i++) {
        c = s_crc_tab[(c ^ p[i]) & 0xFFu] ^ (c >> 8);
    }
    /* esp_rom_crc32_le inverts at both ends, which is why an initial value of
     * 0 gives plain zlib.crc32 -- and why a record written with any other
     * convention is skipped by the board without a word. */
    return c ^ 0xFFFFFFFFu;
}

/* ------------------------------------------------------------------------ */
/* CELL                                                                     */
/* ------------------------------------------------------------------------ */

static uint32_t cell_body_len(void)
{
    return (uint32_t)offsetof(mem_cell_t, crc);
}

int ledger_cell_seal(mem_cell_t *c)
{
    c->magic = MEM_MAGIC_CELL;
    c->crc   = ledger_crc(c, cell_body_len());
    return 0;
}

int ledger_cell_ok(const mem_cell_t *c)
{
    if (c->magic != MEM_MAGIC_CELL) {
        return 0;
    }
    return c->crc == ledger_crc(c, cell_body_len());
}


/* ------------------------------------------------------------------------ */
/* SHA-256, portable, no allocation                                         */
/* ------------------------------------------------------------------------ */

#define ROR32(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static const uint32_t K256[64] = {
    0x428a2f98u, 0x71374491u, 0xb5c0fbcfu, 0xe9b5dba5u, 0x3956c25bu, 0x59f111f1u, 0x923f82a4u, 0xab1c5ed5u,
    0xd807aa98u, 0x12835b01u, 0x243185beu, 0x550c7dc3u, 0x72be5d74u, 0x80deb1feu, 0x9bdc06a7u, 0xc19bf174u,
    0xe49b69c1u, 0xefbe4786u, 0x0fc19dc6u, 0x240ca1ccu, 0x2de92c6fu, 0x4a7484aau, 0x5cb0a9dcu, 0x76f988dau,
    0x983e5152u, 0xa831c66du, 0xb00327c8u, 0xbf597fc7u, 0xc6e00bf3u, 0xd5a79147u, 0x06ca6351u, 0x14292967u,
    0x27b70a85u, 0x2e1b2138u, 0x4d2c6dfcu, 0x53380d13u, 0x650a7354u, 0x766a0abbu, 0x81c2c92eu, 0x92722c85u,
    0xa2bfe8a1u, 0xa81a664bu, 0xc24b8b70u, 0xc76c51a3u, 0xd192e819u, 0xd6990624u, 0xf40e3585u, 0x106aa070u,
    0x19a4c116u, 0x1e376c08u, 0x2748774cu, 0x34b0bcb5u, 0x391c0cb3u, 0x4ed8aa4au, 0x5b9cca4fu, 0x682e6ff3u,
    0x748f82eeu, 0x78a5636fu, 0x84c87814u, 0x8cc70208u, 0x90befffau, 0xa4506cebu, 0xbef9a3f7u, 0xc67178f2u,
};

static void sha256_block(uint32_t h[8], const uint8_t p[64])
{
    uint32_t w[64];

    for (int i = 0; i < 16; i++) {
        w[i] = ((uint32_t)p[4 * i] << 24) | ((uint32_t)p[4 * i + 1] << 16) |
               ((uint32_t)p[4 * i + 2] << 8) | (uint32_t)p[4 * i + 3];
    }
    for (int i = 16; i < 64; i++) {
        uint32_t s0 = ROR32(w[i - 15], 7) ^ ROR32(w[i - 15], 18) ^ (w[i - 15] >> 3);
        uint32_t s1 = ROR32(w[i - 2], 17) ^ ROR32(w[i - 2], 19) ^ (w[i - 2] >> 10);

        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }

    uint32_t a = h[0], b = h[1], c = h[2], d = h[3];
    uint32_t e = h[4], f = h[5], g = h[6], hh = h[7];

    for (int i = 0; i < 64; i++) {
        uint32_t t1 = hh + (ROR32(e, 6) ^ ROR32(e, 11) ^ ROR32(e, 25)) +
                      ((e & f) ^ (~e & g)) + K256[i] + w[i];
        uint32_t t2 = (ROR32(a, 2) ^ ROR32(a, 13) ^ ROR32(a, 22)) +
                      ((a & b) ^ (a & c) ^ (b & c));

        hh = g;
        g  = f;
        f  = e;
        e  = d + t1;
        d  = c;
        c  = b;
        b  = a;
        a  = t1 + t2;
    }
    h[0] += a;
    h[1] += b;
    h[2] += c;
    h[3] += d;
    h[4] += e;
    h[5] += f;
    h[6] += g;
    h[7] += hh;
}

void ledger_sha256(const void *buf, size_t n, uint8_t out[LEDGER_CHAIN_LEN])
{
    uint32_t h[8] = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
                     0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};
    const uint8_t *p = (const uint8_t *)buf;
    size_t   i = 0;

    for (; i + 64 <= n; i += 64) {
        sha256_block(h, p + i);
    }

    uint8_t  tail[128];
    size_t   r = n - i;
    size_t   tl;
    uint64_t bits = (uint64_t)n * 8u;

    memset(tail, 0, sizeof(tail));
    memcpy(tail, p + i, r);
    tail[r] = 0x80;
    tl = (r < 56) ? 64 : 128;
    for (int j = 0; j < 8; j++) {
        tail[tl - 1 - j] = (uint8_t)(bits >> (8 * j));
    }
    sha256_block(h, tail);
    if (tl == 128) {
        sha256_block(h, tail + 64);
    }

    for (int j = 0; j < 8; j++) {
        out[4 * j + 0] = (uint8_t)(h[j] >> 24);
        out[4 * j + 1] = (uint8_t)(h[j] >> 16);
        out[4 * j + 2] = (uint8_t)(h[j] >> 8);
        out[4 * j + 3] = (uint8_t)(h[j]);
    }
}


/* ------------------------------------------------------------------------ */
/* chain                                                                    */
/* ------------------------------------------------------------------------ */

void ledger_chain_step(const uint8_t prev[LEDGER_CHAIN_LEN], uint64_t seq,
                       uint32_t rec_crc, uint8_t out[LEDGER_CHAIN_LEN])
{
    uint8_t buf[LEDGER_CHAIN_LEN + 8 + 4];
    uint8_t next[LEDGER_CHAIN_LEN];

    memcpy(buf, prev, LEDGER_CHAIN_LEN);
    for (int j = 0; j < 8; j++) {
        buf[LEDGER_CHAIN_LEN + j] = (uint8_t)(seq >> (8 * j));
    }
    for (int j = 0; j < 4; j++) {
        buf[LEDGER_CHAIN_LEN + 8 + j] = (uint8_t)(rec_crc >> (8 * j));
    }
    ledger_sha256(buf, sizeof(buf), next);
    memcpy(out, next, LEDGER_CHAIN_LEN);
}

/* ------------------------------------------------------------------------ */
/* EVNT                                                                     */
/* ------------------------------------------------------------------------ */

/* The CRC covers the header only (0..63).  The chain at 64..95 is derived from
 * this CRC, so including it would close a loop: chain needs crc, crc needs
 * chain.  A flipped bit in the chain is caught by recomputation instead. */
static uint32_t evnt_body_len(void)
{
    return (uint32_t)offsetof(ledger_evnt_t, chain);
}

int ledger_evnt_seal(ledger_evnt_t *e)
{
    e->magic = LEDGER_MAGIC_EVNT;
    e->crc   = ledger_crc(e, evnt_body_len());
    return 0;
}

int ledger_evnt_ok(const ledger_evnt_t *e)
{
    if (e->magic != LEDGER_MAGIC_EVNT) {
        return 0;
    }
    return e->crc == ledger_crc(e, evnt_body_len());
}

/* ------------------------------------------------------------------------ */
/* KNWL                                                                     */
/* ------------------------------------------------------------------------ */

static uint32_t knwl_body_len(void)
{
    return (uint32_t)offsetof(ledger_knwl_t, crc);
}

int ledger_knwl_ok(const ledger_knwl_t *k, int64_t now_unix, int have_clock)
{
    if (k->magic != LEDGER_MAGIC_KNWL) {
        return LEDGER_KNWL_INVALID;
    }
    if (k->crc != ledger_crc(k, knwl_body_len())) {
        return LEDGER_KNWL_INVALID;
    }
    if (k->ver != 1) {
        return LEDGER_KNWL_INVALID;
    }
    /* expires_unix == 0 is "never", and without a clock we cannot tell either
     * way: both cases mean the caller must apply the entry, but only the
     * no-clock one has to be announced. */
    if (!have_clock || k->expires_unix == 0) {
        return LEDGER_KNWL_OK;
    }
    if ((uint64_t)now_unix >= k->expires_unix) {
        return LEDGER_KNWL_EXPIRED;
    }
    return LEDGER_KNWL_OK;
}

/* Suppression is the only power an entry has.  It answers "may this entry
 * swallow this event" -- the caller writes kind=LK_KSUPPRESS, sev=0 and keeps
 * every metric, so a suppressed event stays readable and reviewable.  A match
 * can never raise an event, and it is deliberately not allowed to change one. */
int ledger_knwl_match(const ledger_knwl_t *k, uint8_t ev_kind,
                      uint8_t ev_rule, uint8_t ev_deg)
{
    if (k == NULL) {
        return 0;
    }

    if (k->kind <= LK_R4) {
        /* Named rule: both the kind and the rule id have to agree.  Checking
         * both is not redundant -- kind and rule are written by different
         * code paths, and an entry that disagrees with itself must not match. */
        if (k->kind != ev_kind || k->pattern[0] != ev_rule) {
            return 0;
        }
    } else if (k->kind == 4) {
        /* Blanket deg ceiling: any rule event, optionally narrowed to one. */
        if (k->pattern[0] != 0 && k->pattern[0] != ev_rule) {
            return 0;
        }
    } else {
        return 0;               /* unknown target: never matches */
    }

    return (ev_deg <= k->pattern[1]) ? 1 : 0;
}

/* ------------------------------------------------------------------------ */
/* context                                                                  */
/* ------------------------------------------------------------------------ */

static volatile uint16_t s_ctx_run;
static volatile uint16_t s_ctx_phase;

void ledger_set_context(uint16_t run, uint16_t phase)
{
    s_ctx_run   = run;
    s_ctx_phase = phase;
}

void ledger_context(uint16_t *run, uint16_t *phase)
{
    if (run) {
        *run = s_ctx_run;
    }
    if (phase) {
        *phase = s_ctx_phase;
    }
}
