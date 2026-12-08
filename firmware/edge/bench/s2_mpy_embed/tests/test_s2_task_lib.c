/* Host test for s2_task_lib.c (S2-09).  Platform-free: cc the two files and
 * run.  The board compiles the same s2_task_lib.c, so the bytes pinned here
 * are the bytes the firmware parses.
 *
 *   cc -O2 -Wall -Wextra -I.. test_s2_task_lib.c ../s2_task_lib.c -o /tmp/t && /tmp/t
 */
#include <stdio.h>
#include <string.h>

#include "s2_task_lib.h"

static int failures;
static int checks;

static void ok(int cond, const char *what)
{
    checks++;
    if (!cond) {
        failures++;
        printf("FAIL %s\n", what);
    }
}

/* ---- helpers ------------------------------------------------------------ */

static void b64enc(const uint8_t *in, int n, char *out)
{
    static const char A[] =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    int i, w = 0;

    for (i = 0; i + 2 < n; i += 3) {
        out[w++] = A[in[i] >> 2];
        out[w++] = A[((in[i] & 3) << 4) | (in[i + 1] >> 4)];
        out[w++] = A[((in[i + 1] & 15) << 2) | (in[i + 2] >> 6)];
        out[w++] = A[in[i + 2] & 63];
    }
    if (n - i == 1) {
        out[w++] = A[in[i] >> 2];
        out[w++] = A[(in[i] & 3) << 4];
        out[w++] = '=';
        out[w++] = '=';
    } else if (n - i == 2) {
        out[w++] = A[in[i] >> 2];
        out[w++] = A[((in[i] & 3) << 4) | (in[i + 1] >> 4)];
        out[w++] = A[(in[i + 1] & 15) << 2];
        out[w++] = '=';
    }
    out[w] = '\0';
}

static void sha_hex(const void *p, int n, char *hex)
{
    uint8_t h[32];

    st_sha256(p, (size_t)n, h);
    st_hex(h, 32, hex);
}

/* Feeds MTU + MTS frames for a source; returns the last event. */
static st_event_t feed_src(st_asm_t *a, int tid, const char *src,
                           const char *sha_override)
{
    char   line[400], b64[256], hex[65];
    int    n = (int)strlen(src);
    int    nf = (n + ST_CHUNK - 1) / ST_CHUNK;
    int    i;
    st_event_t ev = ST_NONE;
    const char *why = "";

    sha_hex(src, n, hex);
    snprintf(line, sizeof(line), "MTU|%d|%d|%s", tid, n,
             sha_override ? sha_override : hex);
    ev = st_feed(a, line, (int)strlen(line), &why);
    if (ev == ST_ERR) {
        printf("  feed_src MTU refused: %s\n", why);
        return ev;
    }
    for (i = 0; i < nf; i++) {
        int take = n - i * ST_CHUNK > ST_CHUNK ? ST_CHUNK : n - i * ST_CHUNK;

        b64enc((const uint8_t *)src + i * ST_CHUNK, take, b64);
        snprintf(line, sizeof(line), "MTS|%d|%d|%d|%s", tid, i, nf, b64);
        ev = st_feed(a, line, (int)strlen(line), &why);
        if (ev == ST_ERR) {
            printf("  feed_src MTS %d refused: %s\n", i, why);
            return ev;
        }
    }
    return ev;
}

static st_event_t feed_case(st_asm_t *a, int tid, int cid, const char *pay,
                            int omit_shard, int dup_shard)
{
    char   line[400], b64[256], hex[65];
    int    n = (int)strlen(pay);
    int    nf = (n + ST_CHUNK - 1) / ST_CHUNK;
    int    i;
    st_event_t ev = ST_NONE;
    const char *why = "";

    sha_hex(pay, n, hex);
    snprintf(line, sizeof(line), "MTC|%d|%d|%d|%s", tid, cid, n, hex);
    ev = st_feed(a, line, (int)strlen(line), &why);
    if (ev == ST_ERR) {
        printf("  feed_case MTC refused: %s\n", why);
        return ev;
    }
    for (i = 0; i < nf; i++) {
        int take = n - i * ST_CHUNK > ST_CHUNK ? ST_CHUNK : n - i * ST_CHUNK;
        int rep;

        if (i == omit_shard) {
            continue;
        }
        b64enc((const uint8_t *)pay + i * ST_CHUNK, take, b64);
        for (rep = 0; rep < ((i == dup_shard) ? 2 : 1); rep++) {
            snprintf(line, sizeof(line), "MCS|%d|%d|%d|%d|%s", tid, cid, i, nf,
                     b64);
            ev = st_feed(a, line, (int)strlen(line), &why);
            if (ev == ST_ERR) {
                printf("  feed_case MCS %d refused: %s\n", i, why);
                return ev;
            }
        }
    }
    return ev;
}

/* ---- tests -------------------------------------------------------------- */

static void test_sha256(void)
{
    char hex[65];

    sha_hex("", 0, hex);
    ok(strcmp(hex, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855") == 0,
       "sha256(\"\")");
    sha_hex("abc", 3, hex);
    ok(strcmp(hex, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad") == 0,
       "sha256(\"abc\")");
    /* 56 bytes: forces the two-block padding path. */
    sha_hex("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq", 56, hex);
    ok(strcmp(hex, "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1") == 0,
       "sha256(56-byte vector)");
}

static void test_src_round_trip(void)
{
    uint8_t src[ST_SRC_MAX], pay[ST_PAY_MAX];
    st_asm_t a;
    const uint8_t *got;
    int len;
    const char *t = "def f(x):\n    return x + 1\n";

    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(feed_src(&a, 7, t, NULL) == ST_SRC_DONE, "src completes");
    ok(st_src(&a, &got, &len) == 0, "src readable");
    ok(len == (int)strlen(t) && memcmp(got, t, (size_t)len) == 0, "src bytes");
    ok(a.tid == 7 && a.cid == 0, "tid kept");
}

static void test_src_sha_mismatch(void)
{
    uint8_t src[ST_SRC_MAX], pay[ST_PAY_MAX];
    st_asm_t a;

    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(feed_src(&a, 1, "x = 1\n",
                "0000000000000000000000000000000000000000000000000000000000000000") == ST_ERR,
       "wrong sha refused");
    ok(a.have_src_hdr == 0, "refused transfer leaves no header");
}

static void test_one_byte_shard_padding(void)
{
    /* 5 bytes: one shard, base64 with '==' padding. */
    uint8_t src[ST_SRC_MAX], pay[ST_PAY_MAX];
    st_asm_t a;

    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(feed_src(&a, 2, "abcde", NULL) == ST_SRC_DONE, "one shard with padding");
}

static void test_payload_two_shards(void)
{
    uint8_t src[ST_SRC_MAX], pay[ST_PAY_MAX];
    st_asm_t a;
    char  big[300];
    const uint8_t *got;
    int len;
    int i;

    for (i = 0; i < 250; i++) {
        big[i] = (char)('a' + (i % 26));
    }
    big[250] = '\0';
    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(feed_src(&a, 3, "def f():\n    return 0\n", NULL) == ST_SRC_DONE,
       "src for case test");
    ok(feed_case(&a, 3, 9, big, -1, -1) == ST_CASE_DONE, "250 B payload completes");
    ok(st_payload(&a, &got, &len) == 0 && len == 250 &&
       memcmp(got, big, 250) == 0, "payload bytes");
    ok(a.cid == 9, "case id kept");
}

static void test_duplicate_and_missing_shard(void)
{
    uint8_t src[ST_SRC_MAX], pay[ST_PAY_MAX];
    st_asm_t a;
    char  big[200];
    int   i;

    for (i = 0; i < 199; i++) {
        big[i] = (char)('A' + (i % 26));
    }
    big[199] = '\0';

    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(feed_src(&a, 4, "def f():\n    return 1\n", NULL) == ST_SRC_DONE, "src 2");
    /* shard 0 twice, shard 1 missing -> must not complete */
    ok(feed_case(&a, 4, 1, big, 1, 0) == ST_NONE, "missing shard stalls");
    {
        const uint8_t *got;
        int len;

        ok(st_payload(&a, &got, &len) != 0, "incomplete payload not readable");
    }
    /* then the missing shard arrives -> completes exactly once */
    ok(feed_case(&a, 4, 1, big, -1, -1) == ST_CASE_DONE, "late shard completes");
}

static void test_frame_refusals(void)
{
    uint8_t src[ST_SRC_MAX], pay[ST_PAY_MAX];
    st_asm_t a;
    const char *why;

    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(st_feed(&a, "MCS|1|0|0|1|YQ==", 16, &why) == ST_ERR &&
       strcmp(why, "mcs_without_mtc") == 0, "MCS before MTC");
    ok(st_feed(&a, "MTS|1|0|1|YQ==", 16, &why) == ST_ERR &&
       strcmp(why, "mts_without_mtu") == 0, "MTS before MTU");
    ok(st_feed(&a, "MTX|1|2|3", 9, &why) == ST_ERR &&
       strcmp(why, "unknown_frame") == 0, "unknown tag");
    ok(st_feed(&a, "MTU|1|99999|0000000000000000000000000000000000000000000000000000000000000000",
               76, &why) == ST_ERR &&
       strcmp(why, "src_too_long") == 0, "over-long source");
    ok(st_feed(&a, "MTU|1|4|zz", 11, &why) == ST_ERR, "short sha refused");

    /* index outside the declared shard count */
    ok(feed_src(&a, 5, "abcdef", NULL) == ST_SRC_DONE, "src for index test");
    ok(st_feed(&a, "MTU|5|200|0000000000000000000000000000000000000000000000000000000000000000",
               74, &why) == ST_NONE, "MTU 200 B accepted");
    ok(st_feed(&a, "MTS|5|9|2|YQ==", 14, &why) == ST_ERR &&
       strcmp(why, "mts_index") == 0, "shard index >= n");
    ok(st_feed(&a, "MTS|5|0|2|!!!!", 15, &why) == ST_ERR &&
       strcmp(why, "mts_shard") == 0, "bad base64");

    /* S2-11 item 4: a named dispatch rides as MTU's fifth field.  Own
     * assembler: the two frames above left the shared one mid-source. */
    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(st_feed(&a, "MTU|6|200|0000000000000000000000000000000000000000000000000000000000000000|00112233445566aa",
               91, &why) == ST_NONE, "MTU with a dispatch id accepted");
    ok(a.tid == 6 && a.slen == 200, "MTU with a dispatch id parsed");
    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(st_feed(&a, "MTU|7|200|0000000000000000000000000000000000000000000000000000000000000000|00112233445566ZZ",
               91, &why) == ST_ERR && strcmp(why, "bad_mtu") == 0,
       "MTU with a bad dispatch id refused");
}

static void test_crlf_tolerated(void)
{
    uint8_t src[ST_SRC_MAX], pay[ST_PAY_MAX];
    st_asm_t a;
    const char *why;
    static const char z[] =
        "MTU|6|4|0000000000000000000000000000000000000000000000000000000000000000\r\n";

    st_init(&a, src, sizeof(src), pay, sizeof(pay));
    ok(st_feed(&a, z, (int)strlen(z), &why) == ST_NONE, "CRLF line accepted");
    ok(a.slen == 4 && a.tid == 6, "CRLF line parsed");
}

int main(void)
{
    test_sha256();
    test_src_round_trip();
    test_src_sha_mismatch();
    test_one_byte_shard_padding();
    test_payload_two_shards();
    test_duplicate_and_missing_shard();
    test_frame_refusals();
    test_crlf_tolerated();
    printf("%d checks, %d failed\n", checks, failures);
    return failures ? 1 : 0;
}
