/* s2_probe -- see s2_probe.h.
 *
 * No esp_* headers: this file runs on the Mac in the host test and on the
 * board in the probe, and both must produce the same bytes.
 */
#include <stdio.h>
#include <string.h>

#include "s2_probe.h"
#include "ledger.h"

/* One LCG step, the classic Numerical-Recipes constants.  Any deterministic
 * generator would do; what matters is that it is written down here once and
 * that the host test's golden SHA-256 came from an outside implementation. */
#define S2_LCG_MUL 1664525u
#define S2_LCG_ADD 1013904223u
#define S2_LCG_SEED 0x5EED1234u

void s2_probe_fill(uint8_t *buf, size_t n)
{
    uint32_t s = S2_LCG_SEED;

    for (size_t i = 0; i < n; i++) {
        s = s * S2_LCG_MUL + S2_LCG_ADD;
        buf[i] = (uint8_t)(s >> 24);
    }
}

int s2_probe_same(const uint8_t *a, const uint8_t *b, size_t n, size_t *off)
{
    for (size_t i = 0; i < n; i++) {
        if (a[i] != b[i]) {
            if (off) {
                *off = i;
            }
            return 0;
        }
    }
    return 1;
}

void s2_probe_sha256_hex(const void *buf, size_t n, char out[65])
{
    uint8_t d[LEDGER_CHAIN_LEN];
    static const char *hexd = "0123456789abcdef";

    ledger_sha256(buf, n, d);
    for (int i = 0; i < LEDGER_CHAIN_LEN; i++) {
        out[2 * i]     = hexd[d[i] >> 4];
        out[2 * i + 1] = hexd[d[i] & 0x0F];
    }
    out[2 * LEDGER_CHAIN_LEN] = '\0';
}
