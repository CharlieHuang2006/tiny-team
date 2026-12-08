/* mt_final -- see mt_final.h.  Only string.h + stdio.h, so the Mac test
 * compiles the same bytes the boards run. */
#include <stdio.h>
#include <string.h>

#include "mt_final.h"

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

/* 64 lowercase hex; uppercase is refused because the board writes lowercase
 * and a label that matches the card must match byte for byte. */
static int hex64_ok(const char *s)
{
    int i;

    if (s == NULL || strlen(s) != 64) {
        return -1;
    }
    for (i = 0; i < 64; i++) {
        char c = s[i];

        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
            return -1;
        }
    }
    return 0;
}

static int run_ok(const char *s)
{
    int i;

    if (s == NULL || strlen(s) != MT_RUN_HEX) {
        return -1;
    }
    for (i = 0; i < MT_RUN_HEX; i++) {
        char c = s[i];

        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
            return -1;
        }
    }
    return 0;
}

/* ---- the rule ----------------------------------------------------------- */
int mt_run_ok(const char *s)
{
    return (run_ok(s) == 0) ? 1 : 0;
}

int mt_verdict_ok(const char *v)
{
    return (v != NULL && (strcmp(v, "PASS") == 0 || strcmp(v, "FAIL") == 0 ||
                          strcmp(v, "ERROR") == 0 || strcmp(v, "TIMEOUT") == 0 ||
                          strcmp(v, "MEMORY") == 0 ||
                          strcmp(v, "REJECTED") == 0 ||
                          strcmp(v, MT_ABSENT) == 0)) ? 1 : 0;
}

int mt_final_ok(const char *v)
{
    return (v != NULL && (mt_verdict_ok(v) ||
                          strcmp(v, "RUN_MISMATCH") == 0)) ? 1 : 0;
}

int mt_check_final(const char *va, const char *vb, const char *final_v)
{
    int a_absent, b_absent;

    if (!mt_verdict_ok(va) || !mt_verdict_ok(vb) || !mt_final_ok(final_v)) {
        return -1;
    }
    a_absent = (strcmp(va, MT_ABSENT) == 0);
    b_absent = (strcmp(vb, MT_ABSENT) == 0);
    if (a_absent && b_absent) {
        return -1;                  /* nobody ran it: not a result */
    }
    if (a_absent || b_absent) {
        /* One board missing is ERROR (S2-05's rule, kept): letting the board
         * that did answer decide alone is exactly the single-board shortcut
         * this ticket exists to remove. */
        return (strcmp(final_v, "ERROR") == 0) ? 0 : -1;
    }
    if (strcmp(final_v, "ERROR") == 0) {
        /* ERROR is a verdict in this lane (the task raised), so two ERRORs are
         * ERROR; it is refused only when it would hide two *other* verdicts.
         * The judge lane's stricter reading dropped every ERROR case at the
         * coordinator (S2-10 first run: "pair dropped: no valid run id"). */
        return (strcmp(va, "ERROR") == 0 && strcmp(vb, "ERROR") == 0) ? 0 : -1;
    }
    if (strcmp(final_v, "RUN_MISMATCH") == 0) {
        return 0;                   /* verdicts or bytes differed: never PASS */
    }
    /* Otherwise both boards agreed, and the final says what they agreed on. */
    return (strcmp(va, final_v) == 0 && strcmp(vb, final_v) == 0) ? 0 : -1;
}

static int build(char *out, int cap, const char *tag, uint32_t task,
                 uint32_t case_id, const char *final_v, const char *va,
                 const char *vb, const char *got_hex, const char *run)
{
    int n;

    if (out == NULL || cap <= 0 ||
        mt_check_final(va, vb, final_v) != 0 || run_ok(run) != 0) {
        return -1;
    }
    if (strcmp(got_hex, MT_ABSENT) != 0 && hex64_ok(got_hex) != 0) {
        return -1;
    }
    n = snprintf(out, (size_t)cap, "%s|%lu|%lu|%s|%s|%s|%s|%s\n", tag,
                 (unsigned long)task, (unsigned long)case_id, final_v, va, vb,
                 got_hex, run);
    if (n <= 0 || n >= cap || n > MT_LINE_MAX) {
        return -1;
    }
    return n;
}

int mt_build_final(char *out, int cap, uint32_t task, uint32_t case_id,
                   const char *final_v, const char *va, const char *vb,
                   const char *got_hex, const char *run)
{
    return build(out, cap, "MTF", task, case_id, final_v, va, vb, got_hex, run);
}

int mt_build_result(char *out, int cap, uint32_t task, uint32_t case_id,
                    const char *final_v, const char *va, const char *vb,
                    const char *got_hex, const char *run)
{
    return build(out, cap, "MTX", task, case_id, final_v, va, vb, got_hex, run);
}

int mt_build_receipt(char *out, int cap, uint32_t task, uint32_t case_id,
                     const char *run, long seq)
{
    int n;

    if (out == NULL || cap <= 0 || run_ok(run) != 0) {
        return -1;
    }
    if (seq < 0) {
        n = snprintf(out, (size_t)cap, "MTFR|%lu|%lu|%s|%s\n",
                     (unsigned long)task, (unsigned long)case_id, run,
                     MT_ABSENT);
    } else {
        n = snprintf(out, (size_t)cap, "MTFR|%lu|%lu|%s|%ld\n",
                     (unsigned long)task, (unsigned long)case_id, run, seq);
    }
    if (n <= 0 || n >= cap || n > MT_LINE_MAX) {
        return -1;
    }
    return n;
}

/* ---- parsers ------------------------------------------------------------ */
int mt_parse_final(const char *line, int len, mt_rec_t *out)
{
    char    buf[MT_LINE_MAX + 1];
    char   *f[9];
    int     nf;
    mt_rec_t r;

    if (line == NULL || out == NULL || len <= 0 || len > MT_LINE_MAX ||
        line[len - 1] != '\n') {
        return -1;
    }
    memcpy(buf, line, (size_t)(len - 1));
    buf[len - 1] = '\0';
    nf = split_fields(buf, f, 9);
    if (nf != 8 || strcmp(f[0], "MTF") != 0) {
        return -1;
    }
    memset(&r, 0, sizeof(r));
    if (u32_get(f[1], &r.task) != 0 || u32_get(f[2], &r.case_id) != 0) {
        return -1;
    }
    if (strlen(f[3]) >= sizeof(r.final_v) || strlen(f[4]) >= sizeof(r.va) ||
        strlen(f[5]) >= sizeof(r.vb)) {
        return -1;
    }
    snprintf(r.final_v, sizeof(r.final_v), "%s", f[3]);
    snprintf(r.va, sizeof(r.va), "%s", f[4]);
    snprintf(r.vb, sizeof(r.vb), "%s", f[5]);
    if (mt_check_final(r.va, r.vb, r.final_v) != 0) {
        return -1;
    }
    if (strcmp(f[6], MT_ABSENT) != 0 && hex64_ok(f[6]) != 0) {
        return -1;
    }
    snprintf(r.got_hex, sizeof(r.got_hex), "%s", f[6]);
    if (run_ok(f[7]) != 0) {
        return -1;
    }
    snprintf(r.run, sizeof(r.run), "%s", f[7]);
    *out = r;
    return 0;
}

int mt_parse_receipt(const char *line, int len, uint32_t *task,
                     uint32_t *case_id, char run[MT_RUN_HEX + 1], long *seq)
{
    char     buf[MT_LINE_MAX + 1];
    char    *f[6];
    int      nf;
    uint32_t t = 0, c = 0;

    if (line == NULL || task == NULL || case_id == NULL || run == NULL ||
        seq == NULL || len <= 0 || len > MT_LINE_MAX ||
        line[len - 1] != '\n') {
        return -1;
    }
    memcpy(buf, line, (size_t)(len - 1));
    buf[len - 1] = '\0';
    nf = split_fields(buf, f, 6);
    if (nf != 5 || strcmp(f[0], "MTFR") != 0) {
        return -1;
    }
    if (u32_get(f[1], &t) != 0 || u32_get(f[2], &c) != 0 || run_ok(f[3]) != 0) {
        return -1;
    }
    if (strcmp(f[4], MT_ABSENT) == 0) {
        *seq = -1;
    } else {
        uint32_t s = 0;

        if (u32_get(f[4], &s) != 0 || s > 0x7FFFFFFFu) {
            return -1;
        }
        *seq = (long)s;
    }
    *task = t;
    *case_id = c;
    memcpy(run, f[3], (size_t)(MT_RUN_HEX + 1));
    return 0;
}

int mt_payload(char *out, int cap, const mt_rec_t *r)
{
    int n;

    if (out == NULL || cap <= 0 || r == NULL ||
        mt_check_final(r->va, r->vb, r->final_v) != 0) {
        return -1;
    }
    n = snprintf(out, (size_t)cap, "%lu|%lu|%s|%s|%s|%s|%s",
                 (unsigned long)r->task, (unsigned long)r->case_id, r->final_v,
                 r->va, r->vb, r->got_hex, r->run);
    if (n <= 0 || n >= cap) {
        return -1;
    }
    return n;
}

int mt_console_spoof(const char *line, int len)
{
    if (line == NULL || len <= 0) {
        return 0;
    }
    /* Every one of these is emitted by the coordinator or by a board's own
     * pairing/write path; a copy arriving on the Mac's serial port is the Mac
     * talking to itself, and would put a result on the card that no pair of
     * boards produced. */
    if ((len >= 4 && strncmp(line, "MTF|", 4) == 0) ||
        (len >= 5 && strncmp(line, "MTFR|", 5) == 0) ||
        (len >= 4 && strncmp(line, "MTR|", 4) == 0) ||
        (len >= 4 && strncmp(line, "MTB|", 4) == 0) ||
        (len >= 4 && strncmp(line, "MTX|", 4) == 0)) {
        return 1;
    }
    return 0;
}

/* ---- dedup -------------------------------------------------------------- */
uint32_t mt_pay32(const char *s, int len)
{
    uint32_t h = 2166136261u;
    int i;

    if (s == NULL || len < 0) {
        return 0;
    }
    for (i = 0; i < len; i++) {
        h ^= (uint8_t)s[i];
        h *= 16777619u;
    }
    return h;
}

void mt_dedup_init(mt_dedup_t *d)
{
    if (d != NULL) {
        memset(d, 0, sizeof(*d));
    }
}

long mt_dedup_lookup(const mt_dedup_t *d, uint32_t task, uint32_t case_id,
                     const char *run, uint32_t pay32)
{
    int i;

    if (d == NULL || run == NULL) {
        return -1;
    }
    for (i = 0; i < MT_DEDUP_SLOTS; i++) {
        if (d->used[i] && d->task[i] == task && d->case_id[i] == case_id &&
            d->pay32[i] == pay32 && strcmp(d->run[i], run) == 0) {
            return d->seq[i];
        }
    }
    return -1;
}

void mt_dedup_put(mt_dedup_t *d, uint32_t task, uint32_t case_id,
                  const char *run, uint32_t pay32, long seq)
{
    uint32_t i;

    if (d == NULL || run == NULL) {
        return;
    }
    i = d->tick % MT_DEDUP_SLOTS;
    d->tick++;
    d->task[i] = task;
    d->case_id[i] = case_id;
    snprintf(d->run[i], sizeof(d->run[i]), "%s", run);
    d->pay32[i] = pay32;
    d->seq[i] = seq;
    d->used[i] = 1;
}
