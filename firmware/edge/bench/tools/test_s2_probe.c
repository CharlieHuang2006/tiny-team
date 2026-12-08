/*
 * test_s2_probe -- host-side checks for the S2-01 read-back probe.
 *
 * S2-01 asks one question of the board: can unit B write four fixed kilobytes
 * to the card and read them back unchanged?  The verdict is only worth
 * anything if the four kilobytes themselves are not the bug, so the payload
 * and the comparison live in a platform-free file that is compiled twice --
 * once into the firmware, once into this test.
 *
 *   P1  payload is deterministic: two fills are byte-identical, and the bytes
 *       are not a constant (a constant would pass a read-back even if the
 *       reader returned zeros for a whole block)
 *   P2  the payload at length n-1 differs from length n, so a truncated write
 *       cannot masquerade as a short clean read
 *   P3  sha256 of the 4096-byte payload equals a value taken from an
 *       independent implementation (python hashlib), not from this code
 *   P4  compare reports the FIRST differing offset -- at 0, at n-1, and only
 *       when the buffers differ
 *
 * Build & run:
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I bench/main -o /tmp/test_s2_probe \
 *      bench/main/ledger.c bench/main/s2_probe.c bench/tools/test_s2_probe.c
 *   /tmp/test_s2_probe
 *
 * Exit code is the number of failed checks, so a script can gate on it.
 */
#include <stdio.h>
#include <string.h>
#include <stdint.h>

#include "s2_probe.h"

static int g_fail;

static void chk(const char *name, int cond)
{
    printf("  %-4s %s\n", cond ? "ok" : "FAIL", name);
    if (!cond) {
        g_fail++;
    }
}

/* Golden value from python:
 *   s=0x5EED1234; for i in range(4096): s=(s*1664525+1013904223)&0xFFFFFFFF;
 *   out.append(s>>24 & 0xFF)
 *   hashlib.sha256(bytes(out)).hexdigest()
 * If this string and the code ever disagree, the code is wrong: the point of
 * an outside implementation is that it cannot share the code's mistake. */
static const char *GOLDEN_4096 =
    "5d9a1bd89ca0bcf1a0053b7f1a1b39185020a448ec00435bc3ed35783a4bc7f5";

static int all_same(const uint8_t *p, size_t n)
{
    for (size_t i = 1; i < n; i++) {
        if (p[i] != p[0]) {
            return 0;
        }
    }
    return 1;
}

static void p1_deterministic(void)
{
    static uint8_t a[S2_PROBE_LEN], b[S2_PROBE_LEN];

    memset(a, 0, sizeof(a));
    memset(b, 0xFF, sizeof(b));
    s2_probe_fill(a, sizeof(a));
    s2_probe_fill(b, sizeof(b));

    chk("payload: two fills identical", memcmp(a, b, sizeof(a)) == 0);
    chk("payload: not a constant byte", !all_same(a, sizeof(a)));
    chk("payload: does not depend on prior contents",
        memcmp(a, b, sizeof(a)) == 0 && a[0] == 0x4a);
}

static void p2_truncation(void)
{
    static uint8_t a[S2_PROBE_LEN], b[S2_PROBE_LEN];
    size_t off = 0;

    s2_probe_fill(a, sizeof(a));
    /* A read that comes back one byte short leaves the tail of the buffer as it
     * was; this is exactly what a card that caps a transfer at a sector
     * boundary does.  Comparing must catch it at the last byte, or a short
     * read would be reported as a clean round trip. */
    memset(b, 0, sizeof(b));
    s2_probe_fill(b, sizeof(b) - 1);
    chk("length: a short write is not equal to the full one",
        s2_probe_same(a, b, sizeof(a), &off) == 0);
    chk("length: the short write is caught at its last byte", off == S2_PROBE_LEN - 1);
    chk("length: probe length is 4096", S2_PROBE_LEN == 4096);
}

static void p3_sha(void)
{
    static uint8_t a[S2_PROBE_LEN];
    char hex[65];

    s2_probe_fill(a, sizeof(a));
    s2_probe_sha256_hex(a, sizeof(a), hex);
    chk("sha256: 64 hex chars", strlen(hex) == 64);
    printf("       got %s\n", hex);
    chk("sha256: matches python hashlib", strcmp(hex, GOLDEN_4096) == 0);

    a[0] ^= 1u;
    char hex2[65];
    s2_probe_sha256_hex(a, sizeof(a), hex2);
    chk("sha256: one flipped byte changes it", strcmp(hex2, GOLDEN_4096) != 0);
}

static void p4_compare(void)
{
    static uint8_t a[S2_PROBE_LEN], b[S2_PROBE_LEN];
    size_t off = 12345;

    s2_probe_fill(a, sizeof(a));
    memcpy(b, a, sizeof(a));

    chk("compare: equal buffers are equal", s2_probe_same(a, b, sizeof(a), &off) == 1);
    chk("compare: equal leaves the offset alone", off == 12345);

    b[0] ^= 0x80u;
    off = 999;
    chk("compare: flip at 0 is caught", s2_probe_same(a, b, sizeof(a), &off) == 0);
    chk("compare: flip at 0 reports 0", off == 0);

    b[0] ^= 0x80u;
    b[S2_PROBE_LEN - 1] ^= 0x01u;
    off = 999;
    chk("compare: flip at the last byte is caught",
        s2_probe_same(a, b, sizeof(a), &off) == 0);
    chk("compare: flip at the last byte reports n-1", off == S2_PROBE_LEN - 1);

    /* A NULL out pointer must be allowed: the firmware only wants the verdict
     * on the happy path, and passing &off everywhere invites a stale read. */
    chk("compare: NULL offset pointer is allowed",
        s2_probe_same(a, b, sizeof(a), NULL) == 0);
}

int main(void)
{
    printf("== s2_probe self-check ==\n");
    p1_deterministic();
    p2_truncation();
    p3_sha();
    p4_compare();
    printf("== %s (%d failed) ==\n", g_fail ? "FAIL" : "all checks passed", g_fail);
    return g_fail;
}
