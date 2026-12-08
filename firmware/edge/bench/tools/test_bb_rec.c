/*
 * test_bb_rec -- replay the Python vectors through the C record code.
 *
 * The contract is `code/bb_model.py`: 22 vectors with a frozen SHA-256 of the
 * card image.  If the firmware's builder, frame parser and fragment assembler
 * produce the same bytes for the same events, then "firmware and model agree
 * about the format" is a checked claim and not a hope.
 *
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I main \
 *      main/ledger.c main/bb_rec.c tools/test_bb_rec.c -o /tmp/test_bb_rec
 *   /tmp/test_bb_rec
 *
 * Exit code is the number of failed checks.
 */
#include <stdio.h>
#include <string.h>
#include <stdint.h>

#include "bb_rec.h"
#include "ledger.h"
#include "bb_vectors.h"

static int g_fail;

static void chk(const char *name, int cond)
{
    printf("  %-4s %s\n", cond ? "ok" : "FAIL", name);
    if (!cond) {
        g_fail++;
    }
}

/* ---- vector replay ------------------------------------------------------ */
static uint8_t  g_img[128 * 1024];
static size_t   g_len;
static uint64_t g_seq;
static uint32_t g_boot;
static uint8_t  g_chain[BB_CHAIN_LEN];

static void sink(void *ctx, const bb_meta_t *m, const uint8_t *payload,
                 uint32_t len)
{
    static uint8_t rec[BB_HDR_LEN + BB_MAX_PAYLOAD];
    bb_meta_t mm = *m;

    (void)ctx;
    mm.seq = g_seq;
    mm.boot_count = g_boot;
    if (bb_build_record(&mm, payload, len, g_chain, rec, g_chain) != 0) {
        chk("record build", 0);
        return;
    }
    if (g_len + BB_HDR_LEN + len > sizeof(g_img)) {
        chk("image overflow", 0);
        return;
    }
    memcpy(g_img + g_len, rec, BB_HDR_LEN + len);
    g_len += BB_HDR_LEN + len;
    g_seq++;
}

static void hexify(const uint8_t *p, int n, char *out)
{
    static const char *d = "0123456789abcdef";

    for (int i = 0; i < n; i++) {
        out[2 * i] = d[p[i] >> 4];
        out[2 * i + 1] = d[p[i] & 15];
    }
    out[2 * n] = '\0';
}

static void replay(const bb_vec_t *v)
{
    bb_asm_t asm_;
    char name[160];
    uint8_t digest[BB_CHAIN_LEN];
    char hexgot[65];
    int records;

    g_len = 0;
    g_seq = 0;
    g_boot = 0;
    memset(g_chain, 0, sizeof(g_chain));
    bb_asm_init(&asm_);

    for (int i = 0; i < v->nops; i++) {
        const bb_vec_op_t *op = &v->ops[i];

        if (op->boot) {
            bb_meta_t m;
            uint8_t rec[BB_HDR_LEN];

            memset(&m, 0, sizeof(m));
            m.seq = g_seq;
            m.t_board_ms = op->at;
            m.boot_count = op->boot_count;
            m.src = BB_SRC_SYS;
            m.kind = BB_KIND_BOOT;
            if (bb_build_record(&m, NULL, 0, g_chain, rec, g_chain) != 0) {
                chk("boot record", 0);
                return;
            }
            memcpy(g_img + g_len, rec, BB_HDR_LEN);
            g_len += BB_HDR_LEN;
            g_seq++;
            g_boot = op->boot_count;
        } else {
            bb_frame_t f;
            uint8_t chunk[BB_CHUNK];
            int len = (int)strlen(op->line);

            if (bb_parse_frame(op->line, len, &f, chunk, sizeof(chunk)) != 0) {
                printf("  FAIL parse %s op %d\n", v->name, i);
                g_fail++;
                return;
            }
            (void)bb_asm_feed(&asm_, op->at, &f, chunk, sink, NULL);
        }
    }
    bb_asm_flush(&asm_, v->nops ? v->ops[v->nops - 1].at : 0, sink, NULL);
    records = (int)g_seq;

    ledger_sha256(g_img, g_len, digest);
    hexify(digest, BB_CHAIN_LEN, hexgot);
    snprintf(name, sizeof(name), "%s (%d records, %d B)", v->name, records,
             (int)g_len);
    int ok = (records == v->records) && (strcmp(hexgot, v->sha256) == 0);

    chk(name, ok);
    if (!ok) {
        printf("       got  %d records  sha %s\n", records, hexgot);
        printf("       want %d records  sha %s\n", v->records, v->sha256);
    }
}

/* ---- wire-level checks -------------------------------------------------- */
static void wire_checks(void)
{
    bb_frame_t f;
    uint8_t chunk[BB_CHUNK];
    const char *good = "BB1|9|1700000000123|2|0|1|2|AP9oaQ==\n";
    const char *no_lf = "BB1|9|1700000000123|2|0|1|2|AP9oaQ==";
    static const char *bad[] = {
        "BB2|9|1|0|0|0|1|eA==\n",                   /* magic               */
        "BB1|9|1|0|0|0|eA==\n",                     /* 7 fields            */
        "BB1|9|1|0|0|0|1|eA==|x\n",                 /* 9 fields            */
        "BB1|9|1|0|0|0|1|***\n",                    /* base64              */
        "BB1|9|1|9|0|0|1|eA==\n",                   /* source              */
        "BB1|9|1|0|9|0|1|eA==\n",                   /* kind                */
        "BB1|9|1|0|0|1|1|eA==\n",                   /* frag_i >= frag_n    */
        "BB1|9|1|0|0|0|0|eA==\n",                   /* frag_n 0            */
        "BB1|0|1|0|0|0|1|eA==\n",                   /* msg_id 0            */
        "BB1|9|1|0|0|-1|1|eA==\n",                  /* negative            */
        "BB1|x|1|0|0|0|1|eA==\n",                   /* non-numeric         */
    };

    chk("parse: good frame", bb_parse_frame(good, (int)strlen(good), &f, chunk,
                                            sizeof(chunk)) == 0);
    chk("parse: fields", f.msg_id == 9 && f.src == 2 && f.frag_i == 1 &&
        f.frag_n == 2 && f.chunk_len == 4 && chunk[0] == 0x00 &&
        chunk[1] == 0xff && chunk[2] == 0x68 && chunk[3] == 'i');
    chk("parse: LF is optional (the console strips it)",
        bb_parse_frame(no_lf, (int)strlen(no_lf), &f, chunk, sizeof(chunk)) == 0);

    for (unsigned i = 0; i < sizeof(bad) / sizeof(bad[0]); i++) {
        char label[64];

        snprintf(label, sizeof(label), "parse: rejects case %u", i);
        chk(label, bb_parse_frame(bad[i], (int)strlen(bad[i]), &f, chunk,
                                  sizeof(chunk)) < 0);
    }

    /* base64 round trip, including the sizes that produce padding */
    for (int n = 0; n <= BB_CHUNK; n += 17) {
        uint8_t in[BB_CHUNK];
        uint8_t out[BB_CHUNK + 8];
        char enc[4 * BB_CHUNK];
        int el, dl;

        for (int i = 0; i < n; i++) {
            in[i] = (uint8_t)(i * 7 + 3);
        }
        el = bb_b64_encode(in, (uint32_t)n, enc, sizeof(enc));
        dl = bb_b64_decode(enc, el, out, sizeof(out));
        if (el < 0 || dl != n || memcmp(in, out, (size_t)n) != 0) {
            chk("base64 round trip", 0);
            return;
        }
    }
    chk("base64 round trip (0..128 step 17)", 1);

    {
        uint8_t payload[BB_CHUNK];
        char line[BB_MAX_LINE + 8];
        int w;

        for (int i = 0; i < BB_CHUNK; i++) {
            payload[i] = (uint8_t)(0xF0 ^ i);
        }
        w = bb_build_dump_frame(line, sizeof(line), 12345, 0, 1, payload,
                                BB_CHUNK);
        chk("dump frame: fits and starts with BBD|",
            w > 0 && w <= BB_MAX_LINE && strncmp(line, "BBD|12345|0|1|", 14) == 0);
    }
}

/* ---- assembler checks --------------------------------------------------- */
typedef struct {
    int n;
    int lost;
    int lines;
    uint32_t last_len;
    char last[64];
} collect_t;

static void collect(void *ctx, const bb_meta_t *m, const uint8_t *payload,
                    uint32_t len)
{
    collect_t *c = (collect_t *)ctx;

    c->n++;
    if (m->kind == BB_KIND_FRAG_LOST) {
        c->lost++;
        snprintf(c->last, sizeof(c->last), "%.*s", (int)len, payload);
    } else {
        c->lines++;
        c->last_len = len;
    }
}

static void asm_checks(void)
{
    bb_asm_t a;
    bb_frame_t f;
    uint8_t chunk[BB_CHUNK];
    collect_t c;
    const char *f0 = "BB1|5|77|1|0|0|2|AAAAAAAAAAA=";
    const char *f1 = "BB1|5|77|1|0|1|2|BBBBBBBBBBB=";

    memset(&c, 0, sizeof(c));
    bb_asm_init(&a);
    bb_parse_frame(f1, (int)strlen(f1), &f, chunk, sizeof(chunk));
    chk("asm: first fragment accepted", bb_asm_feed(&a, 100, &f, chunk, collect, &c) == 0);
    bb_parse_frame(f0, (int)strlen(f0), &f, chunk, sizeof(chunk));
    chk("asm: second fragment completes", bb_asm_feed(&a, 120, &f, chunk, collect, &c) == 0);
    chk("asm: one record, 16 bytes", c.n == 1 && c.lines == 1 && c.last_len == 16);

    memset(&c, 0, sizeof(c));
    bb_asm_init(&a);
    bb_parse_frame(f0, (int)strlen(f0), &f, chunk, sizeof(chunk));
    bb_asm_feed(&a, 200, &f, chunk, collect, &c);
    {
        const char *next = "BB1|6|78|0|0|0|1|Z29vZA==";

        bb_parse_frame(next, (int)strlen(next), &f, chunk, sizeof(chunk));
        bb_asm_feed(&a, 300, &f, chunk, collect, &c);
    }
    chk("asm: lost text", c.lost == 1 && strcmp(c.last, "lost:5:1/2") == 0);
    chk("asm: the new message still lands", c.lines == 1);

    memset(&c, 0, sizeof(c));
    bb_asm_init(&a);
    bb_parse_frame(f0, (int)strlen(f0), &f, chunk, sizeof(chunk));
    bb_asm_feed(&a, 1000, &f, chunk, collect, &c);
    chk("asm: not lost before the timeout",
        bb_asm_tick(&a, 1000 + BB_FRAG_TIMEOUT, collect, &c) == 0);
    chk("asm: lost after the timeout",
        bb_asm_tick(&a, 1001 + BB_FRAG_TIMEOUT, collect, &c) == 1 && c.lost == 1);

    memset(&c, 0, sizeof(c));
    bb_asm_init(&a);
    bb_parse_frame(f0, (int)strlen(f0), &f, chunk, sizeof(chunk));
    bb_asm_feed(&a, 10, &f, chunk, collect, &c);
    bb_asm_feed(&a, 11, &f, chunk, collect, &c);
    bb_parse_frame(f1, (int)strlen(f1), &f, chunk, sizeof(chunk));
    bb_asm_feed(&a, 12, &f, chunk, collect, &c);
    chk("asm: duplicate fragment kept once", c.n == 1 && c.last_len == 16);
}

static void rule_checks(void)
{
    printf("-- msg id rule (S2-11) --\n");
    chk("new id is written", bb_msg_rule(0, 0, 0x1111) == BB_MSG_WRITE);
    chk("same content is a duplicate",
        bb_msg_rule(1, 0x1111, 0x1111) == BB_MSG_DUP);
    chk("same id, other content is a conflict",
        bb_msg_rule(1, 0x1111, 0x2222) == BB_MSG_CONFLICT);
    chk("digest unknown after a reboot is a duplicate",
        bb_msg_rule(1, 0, 0x2222) == BB_MSG_DUP);
    chk("payload digest is stable and content sensitive",
        bb_payload32((const uint8_t *)"abc", 3) ==
        bb_payload32((const uint8_t *)"abc", 3) &&
        bb_payload32((const uint8_t *)"abc", 3) !=
        bb_payload32((const uint8_t *)"abd", 3));
}

int main(void)
{
    printf("== bb_rec self-check ==\n");
    for (int i = 0; i < BB_NVECTORS; i++) {
        replay(&BB_VECTORS[i]);
    }
    wire_checks();
    asm_checks();
    rule_checks();
    printf("== %s (%d failed) ==\n", g_fail ? "FAIL" : "all checks passed", g_fail);
    return g_fail;
}


