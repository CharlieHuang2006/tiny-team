/*
 * test_judge_proto -- the upload / sync state machines, on the Mac.
 *
 * judge_lib.c is compiled into both S3s and into this test from the same file,
 * so a green run here is a statement about the code that will run on the
 * board, not about a copy of it.
 *
 * What is pinned:
 *   ASU/AS2  Mac -> B upload: fragments assembled, sha checked, nothing is
 *            committed unless the assembled bytes match the header;
 *   ASS/AS2  B -> A sync: the same assembly, but only ASS is accepted as a
 *            header (an ASU arriving at A is a spoof and must be refused);
 *   ASL      the one status line both boards answer;
 *   ASV      what B says after re-reading ans.bin from the card.
 *
 * The golden digests are external facts, not this code's own output:
 *   sha256("abc") = ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
 *   sha256("")    = e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
 *
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I main \
 *      -o /tmp/test_judge_proto main/judge_lib.c main/ledger.c \
 *      tools/test_judge_proto.c && /tmp/test_judge_proto
 */
#include <stdio.h>
#include <string.h>

#include "judge_lib.h"
#include "ledger.h"

static int fails;
static int checks;

static void ok(int cond, const char *what)
{
    checks++;
    if (!cond) {
        printf("FAIL %s\n", what);
        fails++;
    }
}

#define SHA_ABC   "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
#define SHA_EMPTY "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"

static uint8_t buf[JUDGE_LIB_MAX + 64];
static uint8_t pay[200];
static char    f0[240], f1[240], f73[240];   /* base64 of 128, 72 and 73 B */

static int feed(jl_up_t *u, int allow_asu, const char *line)
{
    return jl_up_feed(u, line, (int)strlen(line), allow_asu);
}

static int mk_as2(char *out, int cap, uint32_t bank, uint32_t i, uint32_t n,
                  const char *b64)
{
    int w = snprintf(out, (size_t)cap, "AS2|%lu|%lu|%lu|%s\n",
                     (unsigned long)bank, (unsigned long)i,
                     (unsigned long)n, b64);

    return (w > 0 && w < cap) ? w : -1;
}

/* Header for an arbitrary payload, so each case reads like the wire. */
static void hdr_for(char *out, int cap, const char *tag, uint32_t bank,
                    const void *p, uint32_t n)
{
    uint8_t d[32];
    char hex[65];
    int i;

    ledger_sha256(p, n, d);
    for (i = 0; i < 32; i++) {
        snprintf(hex + i * 2, 3, "%02x", d[i]);
    }
    snprintf(out, (size_t)cap, "%s|%lu|%lu|%s\n", tag, (unsigned long)bank,
             (unsigned long)n, hex);
}

int main(void)
{
    jl_up_t u;
    char hdr[160];
    char line[300];

    for (int i = 0; i < 200; i++) {
        pay[i] = (uint8_t)('A' + i % 26);
    }
    ok(jl_b64_encode(pay, 128, f0, (int)sizeof(f0)) > 0, "base64 of 128 B");
    ok(jl_b64_encode(pay + 128, 72, f1, (int)sizeof(f1)) > 0, "base64 of 72 B");
    ok(jl_b64_encode(pay + 128, 73, f73, (int)sizeof(f73)) > 0, "base64 of 73 B");

    /* ---- 1. a three-byte upload in one fragment ------------------------- */
    jl_up_init(&u, buf, sizeof(buf));
    ok(feed(&u, 1, "ASU|7|3|" SHA_ABC "\n") == JL_UP_MORE, "upload header accepted");
    ok(feed(&u, 1, "AS2|7|0|1|YWJj\n") == JL_UP_DONE, "single fragment completes");
    ok(u.length == 3 && memcmp(buf, "abc", 3) == 0, "assembled bytes are abc");
    ok(jl_up_check(&u) == 0, "sha256(abc) matches the header");

    /* ---- 2. a 200-byte upload, out of order, then duplicates ------------ */
    hdr_for(hdr, sizeof(hdr), "ASU", 7, pay, 200);
    jl_up_init(&u, buf, sizeof(buf));
    ok(feed(&u, 1, hdr) == JL_UP_MORE, "200-byte header accepted");
    mk_as2(line, sizeof(line), 7, 1, 2, f1);
    ok(feed(&u, 1, line) == JL_UP_MORE, "second fragment first");
    mk_as2(line, sizeof(line), 7, 0, 2, f0);
    ok(feed(&u, 1, line) == JL_UP_DONE, "first fragment completes it");
    ok(memcmp(buf, pay, 200) == 0, "out-of-order assembly is in index order");
    ok(jl_up_check(&u) == 0, "200-byte digest matches");

    jl_up_init(&u, buf, sizeof(buf));
    feed(&u, 1, hdr);
    mk_as2(line, sizeof(line), 7, 0, 2, f0);
    ok(feed(&u, 1, line) == JL_UP_MORE, "duplicate: first copy");
    ok(feed(&u, 1, line) == JL_UP_MORE, "duplicate is not counted twice");
    ok(u.have == 1, "have == 1 after the duplicate");
    mk_as2(line, sizeof(line), 7, 1, 2, f1);
    ok(feed(&u, 1, line) == JL_UP_DONE, "then the missing one completes");

    /* ---- 3. a corrupted payload must fail the digest -------------------- */
    jl_up_init(&u, buf, sizeof(buf));
    feed(&u, 1, "ASU|7|3|" SHA_ABC "\n");
    feed(&u, 1, "AS2|7|0|1|YWJk\n");        /* "abd" */
    ok(jl_up_check(&u) != 0, "one flipped byte is not a match");
    ok(memcmp(buf, "abd", 3) == 0, "the bytes that did arrive are kept for triage");

    /* ---- 4. refusals ---------------------------------------------------- */
    jl_up_init(&u, buf, sizeof(buf));
    ok(feed(&u, 0, "ASU|7|3|" SHA_ABC "\n") == JL_UP_ERR, "A refuses an ASU header");
    ok(feed(&u, 0, "ASS|7|3|" SHA_ABC "\n") == JL_UP_MORE, "A accepts an ASS header");

    jl_up_init(&u, buf, sizeof(buf));
    ok(feed(&u, 1, "ASU|7|2000000|" SHA_ABC "\n") == JL_UP_FULL, "oversize header refused");

    /* A fragment must not be able to bend the shape it declares. */
    hdr_for(hdr, sizeof(hdr), "ASS", 7, pay, 200);
    jl_up_init(&u, buf, sizeof(buf));
    feed(&u, 1, hdr);
    ok(feed(&u, 1, "AS2|7|0|2|!!!!\n") == JL_UP_ERR, "bad base64 refused");
    mk_as2(line, sizeof(line), 8, 0, 2, f0);
    ok(feed(&u, 1, line) == JL_UP_ERR, "wrong bank refused");
    mk_as2(line, sizeof(line), 7, 2, 2, f0);
    ok(feed(&u, 1, line) == JL_UP_ERR, "i >= n refused");
    mk_as2(line, sizeof(line), 7, 0, 2, f0);
    ok(feed(&u, 1, line) == JL_UP_MORE, "a valid first fragment lands");
    mk_as2(line, sizeof(line), 7, 1, 3, f1);
    ok(feed(&u, 1, line) == JL_UP_ERR, "fragment count changed refused");
    mk_as2(line, sizeof(line), 7, 1, 2, f73);
    ok(feed(&u, 1, line) == JL_UP_ERR, "past the declared length refused");
    mk_as2(line, sizeof(line), 7, 1, 2, f1);
    ok(feed(&u, 1, line) == JL_UP_DONE, "the honest second fragment completes it");

    /* A does not accept AS2 without a header. */
    jl_up_init(&u, buf, sizeof(buf));
    ok(feed(&u, 0, "AS2|7|0|1|YWJj\n") == JL_UP_ERR, "fragment without ASS refused");

    /* A second header restarts the assembly (the old one is not kept). */
    jl_up_init(&u, buf, sizeof(buf));
    feed(&u, 1, "ASU|7|3|" SHA_ABC "\n");
    feed(&u, 1, "AS2|7|0|1|YWJj\n");
    ok(feed(&u, 1, "ASU|9|0|" SHA_EMPTY "\n") == JL_UP_DONE, "a 0-byte header is complete");
    ok(u.bank == 9 && u.have == 0 && u.length == 0, "state belongs to the new bank");

    /* ---- 5. the status line --------------------------------------------- */
    {
        char out[128];
        uint8_t zero[32] = { 0 };
        int n = jl_status(out, sizeof(out), 'A', 0, 0, zero);
        ok(n > 0 && strncmp(out, "ASL|A|0|0|00000000", 18) == 0, "ASL: not ready");
        n = jl_status(out, sizeof(out), 'B', 1, 50, zero);
        ok(n > 0 && strncmp(out, "ASL|B|1|50|", 11) == 0, "ASL: ready, 50 entries");
    }

    /* ---- 6. ASV: what the card read back proves ------------------------- */
    {
        char out[128];
        int n;

        memcpy(buf, "abc", 3);      /* case 3 left "abd" behind */
        n = jl_asv(out, sizeof(out), 'B', 50, buf, 3);
        ok(n > 0 && strncmp(out, "ASV|B|50|3|", 11) == 0, "ASV prints count and length");
        ok(strstr(out, SHA_ABC) != NULL, "ASV carries the digest of the bytes read back");
    }

    /* ---- 7. the judge id is the session's, not a constant ----------------- */
    {
        static uint8_t lb[JUDGE_HDR_LEN + JUDGE_ENTRY_LEN];
        jl_lib_t    lv;
        jl_session_t s;
        char        out[JUDGE_LINE_MAX];
        uint8_t     d[32];
        int         r;

        memset(lb, 0, sizeof(lb));
        lb[0] = 0x41; lb[1] = 0x4E; lb[2] = 0x53; lb[3] = 0x31;   /* ANS1 */
        lb[4] = JUDGE_LIB_VER;
        lb[8] = 1;                                  /* one entry */
        lb[JUDGE_HDR_LEN + 0] = 1;                  /* task 1 */
        ledger_sha256("abc", 3, d);
        memcpy(lb + JUDGE_HDR_LEN + 12, d, 32);
        ok(jl_lib_open(lb, sizeof(lb), &lv) == 0, "one-entry library opens");

        jl_session_init(&s, &lv);
        jl_session_set_judge(&s, 'A');
        r = jl_session_feed(&s, "ASQ|1|1|0|3|" SHA_ABC "\n",
                            (int)strlen("ASQ|1|1|0|3|" SHA_ABC "\n"), out,
                            (int)sizeof(out));
        ok(r == 0, "header waits for the fragment");
        r = jl_session_feed(&s, "AS1|1|0|1|YWJj\n",
                            (int)strlen("AS1|1|0|1|YWJj\n"), out,
                            (int)sizeof(out));
        ok(r > 0 && strstr(out, "|PASS|") != NULL, "A's session says PASS");
        ok(r > 0 && out[r - 2] == 'A', "A's reply names judge A, not B");
    }

    printf("%s (%d checks, %d failed)\n", fails == 0 ? "all checks passed" : "FAILURES",
           checks, fails);
    return fails == 0 ? 0 : 1;
}

