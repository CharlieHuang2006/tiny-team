/* bb_rec -- see bb_rec.h.  No esp_* headers: this runs on the Mac too. */
#include <stdio.h>
#include <string.h>

#include "bb_rec.h"
#include "ledger.h"

static int b64val(int c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

int bb_b64_decode(const char *src, int n, uint8_t *out, size_t cap)
{
    if (n < 0 || (n % 4) != 0) {
        return -2;
    }
    int o = 0;
    for (int i = 0; i < n; i += 4) {
        int v[4];
        int pad = 0;

        for (int k = 0; k < 4; k++) {
            char c = src[i + k];

            if (c == '=') {
                /* padding is only legal in the last group, and only at the end */
                if (i + 4 != n || k < 2) {
                    return -1;
                }
                v[k] = 0;
                pad++;
            } else {
                v[k] = b64val((unsigned char)c);
                if (v[k] < 0 || pad != 0) {
                    return -1;
                }
            }
        }
        uint32_t w = ((uint32_t)v[0] << 18) | ((uint32_t)v[1] << 12) |
                     ((uint32_t)v[2] << 6) | (uint32_t)v[3];
        int take = 3 - pad;

        if ((size_t)o + (size_t)take > cap) {
            return -3;
        }
        out[o++] = (uint8_t)(w >> 16);
        if (take >= 2) out[o++] = (uint8_t)(w >> 8);
        if (take == 3) out[o++] = (uint8_t)w;
    }
    return o;
}

uint32_t bb_payload32(const uint8_t *p, uint32_t n)
{
    uint32_t h = 2166136261u;
    uint32_t i;

    if (p == NULL) {
        return 0;
    }
    for (i = 0; i < n; i++) {
        h ^= p[i];
        h *= 16777619u;
    }
    return h;
}

int bb_msg_rule(int seen, uint32_t prev_digest, uint32_t new_digest)
{
    if (!seen) {
        return BB_MSG_WRITE;
    }
    if (prev_digest == 0u || new_digest == 0u) {
        /* Unknown content: the id came off the persisted ring after a reboot.
         * The id source is strictly increasing on the Mac, so this is a resend
         * of a message already written -- the rule S2-03 established. */
        return BB_MSG_DUP;
    }
    return (prev_digest == new_digest) ? BB_MSG_DUP : BB_MSG_CONFLICT;
}

int bb_b64_encode(const uint8_t *src, uint32_t n, char *out, size_t cap)
{
    static const char *T = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t need = ((size_t)n + 2) / 3 * 4 + 1;

    if (need > cap) {
        return -1;
    }
    size_t o = 0;
    for (uint32_t i = 0; i < n; i += 3) {
        uint32_t w = (uint32_t)src[i] << 16;

        if (i + 1 < n) w |= (uint32_t)src[i + 1] << 8;
        if (i + 2 < n) w |= src[i + 2];
        out[o++] = T[(w >> 18) & 63];
        out[o++] = T[(w >> 12) & 63];
        out[o++] = (i + 1 < n) ? T[(w >> 6) & 63] : '=';
        out[o++] = (i + 2 < n) ? T[w & 63] : '=';
    }
    out[o] = '\0';
    return (int)o;
}

static int dec_u32(const char *s, int n, uint32_t *out)
{
    uint64_t v = 0;

    if (n <= 0 || n > 10) {
        return -1;
    }
    for (int i = 0; i < n; i++) {
        if (s[i] < '0' || s[i] > '9') {
            return -1;
        }
        v = v * 10u + (uint64_t)(s[i] - '0');
        if (v > 0xFFFFFFFFull) {
            return -1;
        }
    }
    *out = (uint32_t)v;
    return 0;
}

static int dec_u64(const char *s, int n, uint64_t *out)
{
    uint64_t v = 0;

    if (n <= 0 || n > 20) {
        return -1;
    }
    for (int i = 0; i < n; i++) {
        if (s[i] < '0' || s[i] > '9') {
            return -1;
        }
        v = v * 10u + (uint64_t)(s[i] - '0');
    }
    *out = v;
    return 0;
}

int bb_parse_frame(const char *line, int len, bb_frame_t *f,
                   uint8_t *chunkbuf, size_t cap)
{
    /* The coordinator's console strips the newline before forwarding, so the
     * firmware accepts the line with or without one; everything else is
     * strict. */
    if (len > 0 && line[len - 1] == '\n') {
        len--;
    }
    if (len > BB_MAX_LINE - 1 || len < 8) {
        return -1;
    }
    if (memcmp(line, "BB1|", 4) != 0) {
        return -1;
    }

    int pos[9];
    int nf = 1;

    pos[0] = 0;
    for (int i = 0; i < len; i++) {
        if (line[i] == '|') {
            if (nf >= 8) {
                return -1;
            }
            pos[nf++] = i;
        }
    }
    if (nf != 8) {
        return -1;
    }
    pos[8] = len;

    uint32_t msg_id, src, kind, fi, fn;
    uint64_t t_host;

    if (dec_u32(line + pos[1] + 1, pos[2] - pos[1] - 1, &msg_id) != 0 ||
        dec_u64(line + pos[2] + 1, pos[3] - pos[2] - 1, &t_host) != 0 ||
        dec_u32(line + pos[3] + 1, pos[4] - pos[3] - 1, &src) != 0 ||
        dec_u32(line + pos[4] + 1, pos[5] - pos[4] - 1, &kind) != 0 ||
        dec_u32(line + pos[5] + 1, pos[6] - pos[5] - 1, &fi) != 0 ||
        dec_u32(line + pos[6] + 1, pos[7] - pos[6] - 1, &fn) != 0) {
        return -1;
    }
    if (msg_id < 1u || src > BB_SRC_TASK || kind > BB_KIND_BOOT) {
        return -1;
    }
    if (fn < 1u || fn > 255u || fi >= fn) {
        return -1;
    }

    int clen = bb_b64_decode(line + pos[7] + 1, pos[8] - pos[7] - 1,
                             chunkbuf, cap);

    if (clen < 0 || clen > BB_CHUNK) {
        return -1;
    }

    f->msg_id   = msg_id;
    f->t_host_ms = t_host;
    f->src      = (uint8_t)src;
    f->kind     = (uint8_t)kind;
    f->frag_i   = (uint8_t)fi;
    f->frag_n   = (uint8_t)fn;
    f->chunk_len = (uint32_t)clen;
    return 0;
}

int bb_build_dump_frame(char *out, size_t cap, uint32_t seq, uint8_t frag_i,
                        uint8_t frag_n, const uint8_t *chunk, uint32_t len)
{
    char b64[4 * ((BB_CHUNK + 2) / 3) + 4];
    int n = bb_b64_encode(chunk, len, b64, sizeof(b64));

    if (n < 0) {
        return -1;
    }
    int w = snprintf(out, cap, "BBD|%lu|%u|%u|%s\n", (unsigned long)seq,
                     (unsigned)frag_i, (unsigned)frag_n, b64);
    if (w < 0 || (size_t)w >= cap || w > BB_MAX_LINE) {
        return -1;
    }
    return w;
}

static void put_u32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16);
    p[3] = (uint8_t)(v >> 24);
}

static void put_u64(uint8_t *p, uint64_t v)
{
    for (int i = 0; i < 8; i++) {
        p[i] = (uint8_t)(v >> (8 * i));
    }
}

static uint32_t get_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

uint32_t bb_get_u32(const uint8_t *p) { return get_u32(p); }

uint64_t bb_get_u64(const uint8_t *p)
{
    uint64_t v = 0;

    for (int i = 7; i >= 0; i--) {
        v = (v << 8) | p[i];
    }
    return v;
}

int bb_build_record(const bb_meta_t *m, const uint8_t *payload, uint32_t plen,
                    const uint8_t prev[BB_CHAIN_LEN], uint8_t *out,
                    uint8_t out_hash[BB_CHAIN_LEN])
{
    if (payload == NULL && plen != 0u) {
        return -1;
    }
    if (m->src > BB_SRC_TASK || m->kind > BB_KIND_BOOT) {
        return -1;
    }

    memset(out, 0, BB_HDR_LEN);
    put_u32(out + BB_O_MAGIC, BB_MAGIC);
    out[BB_O_VER] = BB_VER;
    out[BB_O_FLAGS] = 0;
    out[BB_O_SRC] = m->src;
    out[BB_O_KIND] = m->kind;
    put_u64(out + BB_O_SEQ, m->seq);
    put_u64(out + BB_O_TBOARD, m->t_board_ms);
    put_u32(out + BB_O_BOOT, m->boot_count);
    put_u64(out + BB_O_THOST, m->t_host_ms);
    put_u32(out + BB_O_PLEN, plen);
    ledger_sha256(payload, plen, out + BB_O_SHA);
    memcpy(out + BB_O_PREV, prev, BB_CHAIN_LEN);

    if (plen != 0u) {
        memcpy(out + BB_HDR_LEN, payload, plen);
    }

    if (plen > BB_MAX_PAYLOAD) {
        return -1;
    }

    /* The CRC and the content digest both cover header[0..104) then the
     * payload, which are not contiguous inside `out` (crc and rec_hash sit
     * between them).  One scratch buffer, sized for the largest record, keeps
     * this a single pass -- and this function is only ever called from the one
     * writer task, so the static buffer needs no lock. */
    static uint8_t s_body[BB_O_CRC + BB_MAX_PAYLOAD];

    memcpy(s_body, out, BB_O_CRC);
    if (plen != 0u) {
        memcpy(s_body + BB_O_CRC, payload, plen);
    }

    uint32_t crc = ledger_crc(s_body, BB_O_CRC + plen);
    put_u32(out + BB_O_CRC, crc);

    uint8_t digest[BB_CHAIN_LEN];
    ledger_sha256(s_body, BB_O_CRC + plen, digest);

    uint8_t cat[BB_CHAIN_LEN + 8 + BB_CHAIN_LEN];
    memcpy(cat, prev, BB_CHAIN_LEN);
    put_u64(cat + BB_CHAIN_LEN, m->seq);
    memcpy(cat + BB_CHAIN_LEN + 8, digest, BB_CHAIN_LEN);
    ledger_sha256(cat, sizeof(cat), out + BB_O_HASH);

    if (out_hash != NULL) {
        memcpy(out_hash, out + BB_O_HASH, BB_CHAIN_LEN);
    }
    return 0;
}

/* ------------------------------------------------------------------------ */
/* assembler                                                                */
/* ------------------------------------------------------------------------ */
void bb_asm_init(bb_asm_t *a)
{
    memset(a, 0, sizeof(*a));
}

static void emit_lost(bb_msg_t *m, uint64_t now_ms, bb_sink_fn sink, void *ctx)
{
    char buf[48];
    int n = snprintf(buf, sizeof(buf), "lost:%lu:%u/%u",
                     (unsigned long)m->msg_id, (unsigned)m->have,
                     (unsigned)m->frag_n);

    bb_meta_t meta;
    memset(&meta, 0, sizeof(meta));
    meta.src = BB_SRC_SYS;
    meta.kind = BB_KIND_FRAG_LOST;
    meta.t_host_ms = m->t_host_ms;
    meta.t_board_ms = now_ms;
    if (n > 0) {
        sink(ctx, &meta, (const uint8_t *)buf, (uint32_t)n);
    }
    m->used = 0;
}

static bb_msg_t *find_slot(bb_asm_t *a, uint32_t msg_id)
{
    for (int i = 0; i < BB_ASM_SLOTS; i++) {
        if (a->slot[i].used && a->slot[i].msg_id == msg_id) {
            return &a->slot[i];
        }
    }
    return NULL;
}

int bb_asm_feed(bb_asm_t *a, uint64_t now_ms, const bb_frame_t *f,
                const uint8_t *chunk, bb_sink_fn sink, void *ctx)
{
    bb_msg_t *m = find_slot(a, f->msg_id);

    /* A different message arriving means any other half-assembled one died:
     * the link is in-order per sender, so this cannot be a reorder. */
    for (int i = 0; i < BB_ASM_SLOTS; i++) {
        if (a->slot[i].used && a->slot[i].msg_id != f->msg_id) {
            emit_lost(&a->slot[i], now_ms, sink, ctx);
        }
    }

    if (m == NULL) {
        for (int i = 0; i < BB_ASM_SLOTS && m == NULL; i++) {
            if (!a->slot[i].used) {
                m = &a->slot[i];
            }
        }
        if (m == NULL) {
            return -3;      /* cannot happen after the flush above */
        }
        memset(m, 0, sizeof(*m));
        m->used = 1;
        m->msg_id = f->msg_id;
        m->t_host_ms = f->t_host_ms;
        m->first_ms = now_ms;
        m->src = f->src;
        m->kind = f->kind;
        m->frag_n = f->frag_n;
    } else if (m->frag_n != f->frag_n) {
        return -2;          /* the frame contradicts itself */
    }

    if (m->got[f->frag_i]) {
        return 0;           /* duplicate fragment: keep the first copy */
    }
    if (m->total + f->chunk_len > BB_MAX_PAYLOAD) {
        emit_lost(m, now_ms, sink, ctx);
        return -4;
    }

    memcpy(m->buf + m->total, chunk, f->chunk_len);
    m->len[f->frag_i] = f->chunk_len;
    m->got[f->frag_i] = 1;
    m->total += f->chunk_len;
    m->have++;

    if (m->have == m->frag_n) {
        bb_meta_t meta;
        memset(&meta, 0, sizeof(meta));
        meta.src = m->src;
        meta.kind = m->kind;
        meta.t_host_ms = m->t_host_ms;
        meta.t_board_ms = now_ms;
        meta.msg_id = m->msg_id;
        sink(ctx, &meta, m->buf, m->total);
        m->used = 0;
    }
    return 0;
}

int bb_asm_tick(bb_asm_t *a, uint64_t now_ms, bb_sink_fn sink, void *ctx)
{
    int n = 0;

    for (int i = 0; i < BB_ASM_SLOTS; i++) {
        bb_msg_t *m = &a->slot[i];

        if (m->used && now_ms > m->first_ms &&
            now_ms - m->first_ms > BB_FRAG_TIMEOUT) {
            emit_lost(m, now_ms, sink, ctx);
            n++;
        }
    }
    return n;
}

int bb_asm_flush(bb_asm_t *a, uint64_t now_ms, bb_sink_fn sink, void *ctx)
{
    int n = 0;

    for (int i = 0; i < BB_ASM_SLOTS; i++) {
        if (a->slot[i].used) {
            emit_lost(&a->slot[i], now_ms, sink, ctx);
            n++;
        }
    }
    return n;
}

