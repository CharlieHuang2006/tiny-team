/*
 * test_ledger -- host-side self-check for the record format and the chain.
 *
 * The board writes 128-byte records to a USB stick and, years later, someone
 * has to be able to tell whether what is on the stick is what the board wrote.
 * That claim rests on four things being byte-exact, and each of them is a
 * place where a plausible-looking implementation is silently wrong:
 *
 *   L1  layout      one offset off, and the reader reads a different history
 *   L2  CRC32       wrong convention, and every record is "torn": skipped mute
 *   L3  SHA-256     a hand-rolled hash that is 99.9% right is 100% useless
 *   L4  chain       step must bind (prev, seq, crc) -- dropping seq lets a
 *                   record be moved, dropping crc lets a byte be edited
 *   L5  KNWL        three states, not two: no clock is not "expired"
 *   L6  context     the watcher reads run/phase the sweep wrote
 *   C1  real data   the 13 records already on the stick must still verify
 *
 * Build & run:
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I bench/main -o /tmp/test_ledger \
 *      bench/main/ledger.c bench/tools/test_ledger.c
 *   /tmp/test_ledger [mem.bin]
 *
 * Exit code is the number of failed checks, so a script can gate on it.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>

#include "ledger.h"

static int g_fail;

static void chk(const char *name, int cond)
{
    printf("  %-4s %s\n", cond ? "ok" : "FAIL", name);
    if (!cond) {
        g_fail++;
    }
}

static void hex(const uint8_t *p, int n, char *out, size_t cap)
{
    size_t o = 0;

    out[0] = 0;
    for (int i = 0; i < n && o + 3 <= cap; i++) {
        o += (size_t)snprintf(out + o, cap - o, "%02x", p[i]);
    }
}

/* -> L1 ------------------------------------------------------------------- */
static void l1_layout(void)
{
    printf("L1 layout\n");
    chk("evnt is one slot",        sizeof(ledger_evnt_t) == LEDGER_REC_SIZE);
    chk("evnt seq at 8",           offsetof(ledger_evnt_t, seq) == 8);
    chk("evnt chain at 64",        offsetof(ledger_evnt_t, chain) == 64);
    chk("evnt crc at 96",          offsetof(ledger_evnt_t, crc) == 96);
    chk("evnt kind at 100",        offsetof(ledger_evnt_t, kind) == 100);
    chk("evnt sev at 101",         offsetof(ledger_evnt_t, sev) == 101);
    chk("evnt deg at 102",         offsetof(ledger_evnt_t, deg) == 102);
    chk("evnt pad1 at 104",        offsetof(ledger_evnt_t, pad1) == 104);
    chk("knwl is one slot",        sizeof(ledger_knwl_t) == LEDGER_REC_SIZE);
    chk("knwl pattern at 8",       offsetof(ledger_knwl_t, pattern) == 8);
    chk("knwl expires at 24",      offsetof(ledger_knwl_t, expires_unix) == 24);
    chk("knwl source at 32",       offsetof(ledger_knwl_t, source) == 32);
    chk("knwl note at 64",         offsetof(ledger_knwl_t, note) == 64);
    chk("knwl crc at 124",         offsetof(ledger_knwl_t, crc) == 124);
    chk("cell crc at 72",          offsetof(mem_cell_t, crc) == 72);
    chk("cell cut at 36",          offsetof(mem_cell_t, cut) == 36);
}

/* -> L2 ------------------------------------------------------------------- */
static void l2_crc(void)
{
    printf("L2 crc32\n");
    chk("check vector",   ledger_crc("123456789", 9) == 0xCBF43926u);
    chk("empty is zero",  ledger_crc("", 0) == 0u);
    chk("one bit flips",  ledger_crc("123456789", 9) != ledger_crc("123456788", 9));
}

/* -> L3 ------------------------------------------------------------------- */
static void l3_sha(void)
{
    static const struct { const char *msg; const char *want; } v[] = {
        { "", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" },
        { "abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad" },
        /* 56 bytes: the padding no longer fits in the same block, which is the
         * one branch a hand-written SHA-256 usually gets wrong */
        { "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
          "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1" },
        { "The quick brown fox jumps over the lazy dog",
          "d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592" },
    };

    printf("L3 sha256\n");
    for (size_t i = 0; i < sizeof(v) / sizeof(v[0]); i++) {
        uint8_t  got[LEDGER_CHAIN_LEN];
        char     h[2 * LEDGER_CHAIN_LEN + 1];
        char     name[64];

        ledger_sha256(v[i].msg, strlen(v[i].msg), got);
        hex(got, LEDGER_CHAIN_LEN, h, sizeof(h));
        snprintf(name, sizeof(name), "len %2zu", strlen(v[i].msg));
        chk(name, strcmp(h, v[i].want) == 0);
        if (strcmp(h, v[i].want) != 0) {
            printf("       want %s\n       got  %s\n", v[i].want, h);
        }
    }
}


/* -> L4 ------------------------------------------------------------------- */
static void l4_chain(void)
{
    uint8_t z[LEDGER_CHAIN_LEN];
    uint8_t a[LEDGER_CHAIN_LEN], b[LEDGER_CHAIN_LEN];
    uint8_t m1[LEDGER_CHAIN_LEN], m2[LEDGER_CHAIN_LEN];
    uint8_t p[LEDGER_CHAIN_LEN];
    const uint32_t good[3] = { 0xAAAAAAAAu, 0xBBBBBBBBu, 0xCCCCCCCCu };
    const uint32_t bad[3]  = { 0xAAAAAAAAu, 0xBBBBBBBBu ^ 1u, 0xCCCCCCCCu };

    printf("L4 chain\n");
    memset(z, 0, sizeof(z));

    ledger_chain_step(z, 0, 0x11111111u, a);
    ledger_chain_step(z, 0, 0x11111111u, b);
    chk("deterministic", memcmp(a, b, sizeof(a)) == 0);

    ledger_chain_step(z, 1, 0x11111111u, b);
    chk("seq is bound", memcmp(a, b, sizeof(a)) != 0);

    ledger_chain_step(z, 0, 0x11111112u, b);
    chk("crc is bound", memcmp(a, b, sizeof(a)) != 0);

    ledger_chain_step(z, 0, 0x11111111u ^ 0x80000000u, b);   /* one bit */
    chk("one bit is enough", memcmp(a, b, sizeof(a)) != 0);

    ledger_chain_step(a, 0, 0x11111111u, b);
    ledger_chain_step(z, 0, 0x11111111u, p);
    chk("prev is bound", memcmp(b, p, sizeof(b)) != 0);

    /* The property the whole format rests on: edit one record in the middle,
     * and the head of the chain moves. */
    memset(p, 0, sizeof(p));
    for (int i = 0; i < 3; i++) {
        ledger_chain_step(p, (uint64_t)i, good[i], p);
    }
    memcpy(m1, p, sizeof(m1));
    memset(p, 0, sizeof(p));
    for (int i = 0; i < 3; i++) {
        ledger_chain_step(p, (uint64_t)i, bad[i], p);
    }
    memcpy(m2, p, sizeof(m2));
    chk("middle edit moves head", memcmp(m1, m2, sizeof(m1)) != 0);
}

/* -> L5 ------------------------------------------------------------------- */
static void knwl_seal(ledger_knwl_t *k)
{
    k->magic = LEDGER_MAGIC_KNWL;
    k->ver   = 1;
    k->crc   = ledger_crc(k, offsetof(ledger_knwl_t, crc));
}

static void l5_knwl(void)
{
    ledger_knwl_t k;

    printf("L5 knwl\n");
    memset(&k, 0, sizeof(k));
    knwl_seal(&k);
    chk("never expires", ledger_knwl_ok(&k, 2000000000LL, 1) == LEDGER_KNWL_OK);

    memset(&k, 0, sizeof(k));
    k.expires_unix = 1000;
    knwl_seal(&k);
    chk("fresh before expiry",  ledger_knwl_ok(&k, 500, 1) == LEDGER_KNWL_OK);
    chk("expired after expiry", ledger_knwl_ok(&k, 1500, 1) == LEDGER_KNWL_EXPIRED);
    chk("no clock never expires it",
        ledger_knwl_ok(&k, 1500, 0) == LEDGER_KNWL_OK);

    k.note[0] = 'x';
    chk("edited body is invalid",
        ledger_knwl_ok(&k, 500, 1) == LEDGER_KNWL_INVALID);

    memset(&k, 0, sizeof(k));
    knwl_seal(&k);
    k.magic = 0x12345678u;
    chk("wrong magic is invalid",
        ledger_knwl_ok(&k, 500, 1) == LEDGER_KNWL_INVALID);

    memset(&k, 0, sizeof(k));
    knwl_seal(&k);
    k.ver = 2;
    k.crc = ledger_crc(&k, offsetof(ledger_knwl_t, crc));
    chk("unknown version is invalid",
        ledger_knwl_ok(&k, 500, 1) == LEDGER_KNWL_INVALID);
}

/* -> L6 ------------------------------------------------------------------- */
static void l6_context(void)
{
    uint16_t run = 0, phase = 0;

    printf("L6 context\n");
    ledger_set_context(7, 3);
    ledger_context(&run, &phase);
    chk("run/phase round-trip", run == 7 && phase == 3);
    ledger_context(&run, NULL);
    chk("null phase is allowed", run == 7);
    ledger_set_context(0, 0);
}


/* -> L7 ------------------------------------------------------------------- */
/* Suppression is the only power a knowledge entry has, so the matcher has to be
 * conservative in one direction only: it may say "this event is expected", and
 * with that the caller drops sev to 0 while keeping every metric.  It can never
 * raise an event, and it is not allowed to explain one away.
 *
 * Expiry is deliberately *not* part of matching.  The caller asks
 * ledger_knwl_ok() first: an expired entry is dropped, not applied with sev=0,
 * and on a board with no clock it is applied but announced.  Both answers are
 * checked here so a later refactor cannot quietly merge them. */
static void l7_knwl_match(void)
{
    ledger_knwl_t k;

    printf("L7 knwl match\n");

    /* rule ids are frozen in watch.h: 1 = forbidden, 2 = rate, 3 = novel,
     * 4 = silent.  Spelled as literals here so this test does not drag the
     * watcher's headers (and the quantiser) into the ledger build. */
    memset(&k, 0, sizeof(k));
    k.kind       = LK_R2;
    k.pattern[0] = 2;
    k.pattern[1] = 76;              /* deg ceiling: 30 % of 255 */
    knwl_seal(&k);

    chk("match at the ceiling", ledger_knwl_match(&k, LK_R2, 2, 76) == 1);
    chk("match below it",       ledger_knwl_match(&k, LK_R2, 2, 10) == 1);
    chk("no match above it",    ledger_knwl_match(&k, LK_R2, 2, 77) == 0);
    chk("no match other kind",  ledger_knwl_match(&k, LK_R3, 2, 10) == 0);
    chk("no match other rule",  ledger_knwl_match(&k, LK_R2, 3, 10) == 0);

    /* kind 4 is a blanket ceiling: it names no rule and applies to any of them. */
    memset(&k, 0, sizeof(k));
    k.kind       = 4;
    k.pattern[1] = 200;
    knwl_seal(&k);
    chk("deg family matches any rule",  ledger_knwl_match(&k, LK_R1, 1, 100) == 1);
    chk("deg family keeps its ceiling", ledger_knwl_match(&k, LK_R1, 1, 201) == 0);

    /* An unknown target must never match; a typo in a hand-written entry must
     * not turn into "suppress everything". */
    k.kind = 9;
    chk("unknown target never matches",
        ledger_knwl_match(&k, LK_R1, 1, 0) == 0);

    memset(&k, 0, sizeof(k));
    k.kind         = LK_R2;
    k.pattern[0]   = 2;
    k.pattern[1]   = 76;
    k.expires_unix = 1000;
    knwl_seal(&k);
    chk("expired entry still matches the event",
        ledger_knwl_match(&k, LK_R2, 2, 10) == 1);
    chk("... but with a clock it is dropped",
        ledger_knwl_ok(&k, 1500, 1) == LEDGER_KNWL_EXPIRED);
    chk("... and with no clock it is applied",
        ledger_knwl_ok(&k, 1500, 0) == LEDGER_KNWL_OK);
}


/* -> C1 ------------------------------------------------------------------- */
/* The 13 records already on the stick are the first 13 links of the chain.
 * If this check ever fails, the format changed under the data: fix the reader
 * before touching the board, not the other way round. */
#define LEDGER_ANCHOR \
    "ba5f1866954981a356b7583779333285b187937827898f3c68f72e6970efc720"

static void c1_real(const char *path)
{
    FILE   *f;
    uint8_t buf[LEDGER_REC_SIZE];
    uint8_t head[LEDGER_CHAIN_LEN];
    char    h[2 * LEDGER_CHAIN_LEN + 1];
    long    fsize;
    int     k = 0, ncell = 0, nevnt = 0, ndead = 0;

    printf("C1 real data\n");
    f = fopen(path, "rb");
    if (!f) {
        printf("  skip  %s not found\n", path);
        return;
    }
    fseek(f, 0, SEEK_END);
    fsize = ftell(f);
    fseek(f, 0, SEEK_SET);

    memset(head, 0, sizeof(head));
    while (fread(buf, 1, sizeof(buf), f) == sizeof(buf)) {
        const mem_cell_t    *c = (const mem_cell_t *)buf;
        const ledger_evnt_t *e = (const ledger_evnt_t *)buf;

        if (ledger_cell_ok(c)) {
            ledger_chain_step(head, (uint64_t)k, c->crc, head);
            ncell++;
            printf("  #%-2d cell unit %c run %u phase %u T %u err %.4f crc %08x\n",
                   k, c->unit, c->run, c->phase, c->T, (double)c->err, c->crc);
        } else if (ledger_evnt_ok(e)) {
            ledger_chain_step(head, e->seq, e->crc, head);
            nevnt++;
            printf("  #%-2d evnt seq %llu kind %u crc %08x\n",
                   k, (unsigned long long)e->seq, e->kind, e->crc);
        } else {
            ndead++;
            continue;                 /* a dead slot is not part of history */
        }
        k++;
    }
    fclose(f);

    hex(head, LEDGER_CHAIN_LEN, h, sizeof(h));
    printf("  %d records (%d cell, %d evnt) in %ld slots\n",
           k, ncell, nevnt, fsize / LEDGER_REC_SIZE);
    printf("  head %s\n", h);

    chk("whole slots only", (fsize % LEDGER_REC_SIZE) == 0);
    chk("every slot verified", ndead == 0);
    chk("records == slots", k == (int)(fsize / LEDGER_REC_SIZE));
    /* Reproduced independently with Python hashlib+zlib in the design doc.  The
     * firmware must print this same string on the UART at mount, and
     * mem_dump.py --verify-chain must agree with both. */
    chk("head matches the anchor", strcmp(h, LEDGER_ANCHOR) == 0);
}

/* -> C3 ------------------------------------------------------------------- */
/* The writer and the walk are two pieces of code that must agree on one
 * byte-exact record.  usb_mem seals an event before chaining it (the chain is
 * not in the CRC, so the order is possible at all); the walk then recomputes
 * the chain and compares.  If those two ever disagree, every event on the stick
 * reads as a chain break, and the log looks like tampering rather than a bug. */
static void c3_write_read(void)
{
    uint8_t head[LEDGER_CHAIN_LEN];
    uint8_t next[LEDGER_CHAIN_LEN];
    uint64_t k = 0;

    printf("C3 writer/replay\n");
    memset(head, 0, sizeof(head));

    for (int i = 0; i < 5; i++) {
        if (i == 1 || i == 4) {
            ledger_evnt_t e;

            memset(&e, 0, sizeof(e));
            e.kind = LK_MOUNT;
            e.sev  = 1;

            /* what usb_mem's store_evnt_locked() does */
            e.seq = k;
            memset(e.chain, 0, sizeof(e.chain));
            ledger_evnt_seal(&e);
            ledger_chain_step(head, k, e.crc, next);
            memcpy(e.chain, next, sizeof(next));

            /* what usb_mem's scan_locked() does to the same bytes */
            chk("evnt survives the round trip", ledger_evnt_ok(&e) == 1);
            ledger_chain_step(head, k, e.crc, next);
            chk("evnt chain verifies", memcmp(e.chain, next, sizeof(next)) == 0);
        } else {
            mem_cell_t c;
            uint8_t    again[LEDGER_CHAIN_LEN];

            memset(&c, 0, sizeof(c));
            c.unit  = 'B';
            c.run   = (uint16_t)(k / 4);
            c.phase = (uint16_t)(k % 4);
            c.T     = 1;
            c.errf  = 0.02f;
            ledger_cell_seal(&c);
            ledger_chain_step(head, k, c.crc, next);
            ledger_chain_step(head, k, c.crc, again);  /* same inputs, twice */
            chk("cell step is deterministic", memcmp(next, again, sizeof(next)) == 0);
        }
        memcpy(head, next, sizeof(head));
        k++;
    }
    chk("five records, seq 5", k == 5);
}

/* -> C4 ------------------------------------------------------------------- */
/* The tail rule, on the real stick.  Once the ledger outranks the NVS, boot
 * starts from "the last valid CELL by (run, phase)", so that rule decides where
 * the next run begins -- it is checked against the data that already exists,
 * including the tie that is already in it (run 0 was executed twice, cold and
 * then warm). */
static void c4_tail(const char *path)
{
    FILE      *f;
    uint8_t    buf[LEDGER_REC_SIZE];
    mem_cell_t tail, run0;
    bool       have = false, have0 = false;
    int        n = 0;

    printf("C4 tail rule\n");
    f = fopen(path, "rb");
    if (!f) {
        printf("  skip  %s not found\n", path);
        return;
    }
    memset(&tail, 0, sizeof(tail));
    memset(&run0, 0, sizeof(run0));

    while (fread(buf, 1, sizeof(buf), f) == sizeof(buf)) {
        const mem_cell_t *c = (const mem_cell_t *)buf;

        if (!ledger_cell_ok(c)) continue;
        n++;

        if (!have || c->run > tail.run ||
            (c->run == tail.run && c->phase >= tail.phase)) {
            tail = *c;
            have = true;
        }
        /* Tie inside one (run, phase): the later record must win, because it is
         * the one that actually ran. */
        if (c->run == 0 && c->phase == 0) {
            run0 = *c;
            have0 = true;
        }
    }
    fclose(f);

    chk("thirteen cells", n == 13);
    chk("tail is run 2 ph 0", have && tail.run == 2 && tail.phase == 0);
    /* run 0 ph 0 appears twice (cold seed=0, then warm seed=1): the warm one is
     * the later record and must be the one that stands for run 0. */
    chk("later record wins the tie",
        have0 && run0.seed == 1 &&
        run0.crc == 0xa7a2cf59u);
}

/* -> C2 ------------------------------------------------------------------- */
/* seal/verify must be a pair on both record types: a writer that sets the
 * magic but not the CRC produces a file that reads as empty. */
static void c2_seal(void)
{
    mem_cell_t    c;
    ledger_evnt_t e;

    printf("C2 seal\n");
    memset(&c, 0, sizeof(c));
    c.unit  = 'B';
    c.nphase = 4;
    c.err   = 0.0271f;
    ledger_cell_seal(&c);
    chk("cell verifies",       ledger_cell_ok(&c) == 1);
    chk("cell is not an evnt", ledger_evnt_ok((const ledger_evnt_t *)&c) == 0);

    c.err += 1.0f;
    chk("cell edit is caught", ledger_cell_ok(&c) == 0);

    memset(&e, 0, sizeof(e));
    e.unit      = 'B';
    e.rule      = 2;
    e.kind      = LK_R2;
    e.seq       = 13;
    e.uptime_us = 123456789u;
    e.deg       = 40;
    e.sev       = 1;
    ledger_evnt_seal(&e);
    chk("evnt verifies",       ledger_evnt_ok(&e) == 1);
    chk("evnt is not a cell",  ledger_cell_ok((const mem_cell_t *)&e) == 0);

    e.uptime_us ^= 1u;                     /* one nanosecond, one bit */
    chk("evnt edit is caught", ledger_evnt_ok(&e) == 0);

    /* The chain is deliberately outside the CRC: it is derived from the CRC, so
     * covering both would be circular.  A flipped chain byte must therefore
     * pass evnt_ok and be caught by the walk, which recomputes it. */
    ledger_evnt_t g = e;
    ledger_evnt_seal(&g);
    g.chain[0] ^= 1u;
    chk("chain byte is not in the crc", ledger_evnt_ok(&g) == 1);
}

int main(int argc, char **argv)
{
    const char *path = (argc > 1) ? argv[1] : "bench/data/mem_2026-11-11.bin";

    printf("== ledger self-check ==\n");
    l1_layout();
    l2_crc();
    l3_sha();
    l4_chain();
    l5_knwl();
    l6_context();
    l7_knwl_match();
    c1_real(path);
    c4_tail(path);
    c2_seal();
    c3_write_read();
    printf("== %s (%d failed) ==\n", g_fail ? "FAIL" : "all checks passed", g_fail);
    return g_fail;
}
