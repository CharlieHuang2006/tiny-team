/* judge_final -- see judge_final.h.  No esp-idf, no stdlib beyond string.h and
 * stdio.h's snprintf, so the Mac test compiles the same bytes the boards run. */
#include <stdio.h>
#include <string.h>

#include "judge_final.h"

static const char *HEXD = "0123456789abcdef";

/* ---- strict decimal u32 ------------------------------------------------- */
static int u32_ok(const char *s)
{
    uint32_t v = 0;
    const char *p;

    if (s == NULL || s[0] == '\0') {
        return -1;
    }
    if (s[0] == '0' && s[1] != '\0') {
        return -1;                  /* "007" is not 7: one spelling per value */
    }
    for (p = s; *p; p++) {
        if (*p < '0' || *p > '9') {
            return -1;
        }
        if (v > (0xFFFFFFFFu - (uint32_t)(*p - '0')) / 10u) {
            return -1;
        }
        v = v * 10u + (uint32_t)(*p - '0');
    }
    return 0;
}

static int u32_get(const char *s, uint32_t *out)
{
    uint32_t v = 0;
    const char *p;

    if (u32_ok(s) != 0) {
        return -1;
    }
    for (p = s; *p; p++) {
        v = v * 10u + (uint32_t)(*p - '0');
    }
    *out = v;
    return 0;
}

/* ---- field split and hex ------------------------------------------------ */
static int split_fields(char *buf, char **f, int maxf)
{
    int n = 0;
    char *p = buf;

    f[n++] = p;
    while (*p != '\0') {
        if (*p == '|') {
            *p = '\0';
            if (n >= maxf) {
                return -1;
            }
            f[n++] = p + 1;
        }
        p++;
    }
    return n;
}

static int hex64_get(const char *s, uint8_t out[32])
{
    int i;

    if (s == NULL || strlen(s) != 64) {
        return -1;
    }
    for (i = 0; i < 32; i++) {
        int hi = -1, lo = -1, k;

        for (k = 0; k < 2; k++) {
            char c = s[i * 2 + k];
            int  v = -1;

            if (c >= '0' && c <= '9') {
                v = c - '0';
            } else if (c >= 'a' && c <= 'f') {
                v = c - 'a' + 10;
            }
            /* uppercase is refused on purpose: the board writes lowercase, so
             * a label that matches the card text matches byte for byte. */
            if (v < 0) {
                return -1;
            }
            if (k == 0) {
                hi = v;
            } else {
                lo = v;
            }
        }
        out[i] = (uint8_t)((hi << 4) | lo);
    }
    return 0;
}

static void hex64_put(const uint8_t in[32], char out[65])
{
    int i;

    for (i = 0; i < 32; i++) {
        out[i * 2]     = HEXD[in[i] >> 4];
        out[i * 2 + 1] = HEXD[in[i] & 0x0f];
    }
    out[64] = '\0';
}

/* ---- the rule ----------------------------------------------------------- */
int jf_verdict_ok(const char *v)
{
    return (v != NULL && (strcmp(v, "PASS") == 0 || strcmp(v, "FAIL") == 0 ||
                          strcmp(v, "UNKNOWN") == 0 || strcmp(v, "ERROR") == 0 ||
                          strcmp(v, JF_ABSENT) == 0)) ? 1 : 0;
}

int jf_final_ok(const char *v)
{
    return (v != NULL && (jf_verdict_ok(v) || strcmp(v, "JUDGE_MISMATCH") == 0))
           ? 1 : 0;
}

int jf_check_final(const char *va, const char *vb, const char *final_v)
{
    int absent;

    if (!jf_verdict_ok(va) || !jf_verdict_ok(vb) || !jf_final_ok(final_v)) {
        return -1;
    }
    if (strcmp(va, JF_ABSENT) == 0 && strcmp(vb, JF_ABSENT) == 0) {
        return -1;                  /* nobody judged: not a judgement */
    }
    absent = (strcmp(va, JF_ABSENT) == 0 || strcmp(vb, JF_ABSENT) == 0);
    if (absent) {
        /* One judge missing is ERROR (S2-05 rule); anything else would let
         * the judge that did answer decide alone. */
        return (strcmp(final_v, "ERROR") == 0) ? 0 : -1;
    }
    /* Both answered: ERROR would hide two real verdicts behind a transport
     * word, so it is refused here and the two verdicts must be reported. */
    return (strcmp(final_v, "ERROR") == 0) ? -1 : 0;
}

/* ---- builders ----------------------------------------------------------- */
int jf_build_final(char *out, int cap, uint32_t req, uint32_t task,
                   uint32_t case_id, const char *va, const char *vb,
                   const char *final_v, const uint8_t got[32])
{
    char h[65];
    int  n;

    if (out == NULL || cap <= 0 || got == NULL ||
        jf_check_final(va, vb, final_v) != 0) {
        return -1;
    }
    hex64_put(got, h);
    n = snprintf(out, (size_t)cap, "ASF|%lu|%lu|%lu|%s|%s|%s|%s\n",
                 (unsigned long)req, (unsigned long)task,
                 (unsigned long)case_id, va, vb, final_v, h);
    if (n <= 0 || n >= cap || n > JF_LINE_MAX) {
        return -1;
    }
    return n;
}

int jf_build_receipt(char *out, int cap, uint32_t req, long seq)
{
    int n;

    if (out == NULL || cap <= 0) {
        return -1;
    }
    if (seq < 0) {
        n = snprintf(out, (size_t)cap, "ASFR|%lu|%s\n", (unsigned long)req,
                     JF_ABSENT);
    } else {
        n = snprintf(out, (size_t)cap, "ASFR|%lu|%ld\n", (unsigned long)req, seq);
    }
    if (n <= 0 || n >= cap || n > JF_LINE_MAX) {
        return -1;
    }
    return n;
}

/* ---- parsers ------------------------------------------------------------ */
int jf_parse_final(const char *line, int len, jf_rec_t *out)
{
    char   buf[JF_LINE_MAX + 1];
    char  *f[9];
    int    nf;
    jf_rec_t r;

    if (line == NULL || out == NULL || len <= 0 || len > JF_LINE_MAX ||
        line[len - 1] != '\n') {
        return -1;
    }
    memcpy(buf, line, (size_t)(len - 1));
    buf[len - 1] = '\0';
    nf = split_fields(buf, f, 9);
    if (nf != 8 || strcmp(f[0], "ASF") != 0) {
        return -1;
    }
    memset(&r, 0, sizeof(r));
    if (u32_get(f[1], &r.req) != 0 || u32_get(f[2], &r.task) != 0 ||
        u32_get(f[3], &r.case_id) != 0) {
        return -1;
    }
    if (strlen(f[4]) >= sizeof(r.va) || strlen(f[5]) >= sizeof(r.vb) ||
        strlen(f[6]) >= sizeof(r.final_v)) {
        return -1;
    }
    snprintf(r.va, sizeof(r.va), "%s", f[4]);
    snprintf(r.vb, sizeof(r.vb), "%s", f[5]);
    snprintf(r.final_v, sizeof(r.final_v), "%s", f[6]);
    if (jf_check_final(r.va, r.vb, r.final_v) != 0) {
        return -1;
    }
    if (hex64_get(f[7], r.got) != 0) {
        return -1;
    }
    *out = r;
    return 0;
}

int jf_parse_receipt(const char *line, int len, uint32_t *req, long *seq)
{
    char     buf[JF_LINE_MAX + 1];
    char    *f[4];
    int      nf;
    uint32_t q = 0;

    if (line == NULL || req == NULL || seq == NULL || len <= 0 ||
        len > JF_LINE_MAX || line[len - 1] != '\n') {
        return -1;
    }
    memcpy(buf, line, (size_t)(len - 1));
    buf[len - 1] = '\0';
    nf = split_fields(buf, f, 4);
    if (nf != 3 || strcmp(f[0], "ASFR") != 0) {
        return -1;
    }
    if (u32_get(f[1], &q) != 0) {
        return -1;
    }
    if (strcmp(f[2], JF_ABSENT) == 0) {
        *req = q;
        *seq = -1;
        return 0;
    }
    {
        uint32_t s = 0;

        if (u32_get(f[2], &s) != 0 || s > 0x7FFFFFFFu) {
            return -1;
        }
        *req = q;
        *seq = (long)s;
    }
    return 0;
}

int jf_payload(char *out, int cap, const jf_rec_t *r)
{
    char h[65];
    int  n;

    if (out == NULL || cap <= 0 || r == NULL ||
        jf_check_final(r->va, r->vb, r->final_v) != 0) {
        return -1;
    }
    hex64_put(r->got, h);
    n = snprintf(out, (size_t)cap, "%lu|%lu|%lu|%s|%s|%s|%s",
                 (unsigned long)r->req, (unsigned long)r->task,
                 (unsigned long)r->case_id, r->va, r->vb, r->final_v, h);
    if (n <= 0 || n >= cap) {
        return -1;
    }
    return n;
}

int jf_console_spoof(const char *line, int len)
{
    if (line == NULL || len <= 0) {
        return 0;
    }
    if (len >= 4 && strncmp(line, "ASF|", 4) == 0) {
        return 1;
    }
    if (len >= 5 && strncmp(line, "ASFR|", 5) == 0) {
        return 1;
    }
    return 0;
}

/* ---- dedup -------------------------------------------------------------- */
void jf_dedup_init(jf_dedup_t *d)
{
    if (d != NULL) {
        memset(d, 0, sizeof(*d));
    }
}

long jf_dedup_lookup(const jf_dedup_t *d, uint32_t req)
{
    int i;

    if (d == NULL) {
        return -1;
    }
    for (i = 0; i < JF_DEDUP_SLOTS; i++) {
        if (d->used[i] && d->req[i] == req) {
            return d->seq[i];
        }
    }
    return -1;
}

void jf_dedup_put(jf_dedup_t *d, uint32_t req, long seq)
{
    uint32_t i;

    if (d == NULL) {
        return;
    }
    i = d->tick % JF_DEDUP_SLOTS;
    d->tick++;
    d->req[i]  = req;
    d->seq[i]  = seq;
    d->used[i] = 1;
}
