/*
 * judge_lib -- see judge_lib.h.  No esp-idf, no malloc, no file I/O: only the
 * formats and the state machine, so the same file runs on both S3s and in the
 * Mac host test.
 */
#include <stdio.h>
#include <string.h>

#include "judge_lib.h"
#include "ledger.h"

static uint32_t rd_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static void wr_u32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xffu);
    p[1] = (uint8_t)((v >> 8) & 0xffu);
    p[2] = (uint8_t)((v >> 16) & 0xffu);
    p[3] = (uint8_t)((v >> 24) & 0xffu);
}

/* ---- library ------------------------------------------------------------ */
int jl_lib_check(const uint8_t *buf, uint32_t len)
{
    uint32_t magic, count;

    if (buf == NULL || len < JUDGE_HDR_LEN) {
        return -1;
    }
    magic = rd_u32(buf);
    count = rd_u32(buf + 8);
    if (magic != JUDGE_LIB_MAGIC || buf[4] != JUDGE_LIB_VER) {
        return -2;
    }
    if (len != JUDGE_HDR_LEN + count * JUDGE_ENTRY_LEN) {
        return -3;
    }
    return 0;
}

int jl_lib_open(const uint8_t *buf, uint32_t len, jl_lib_t *out)
{
    int r = jl_lib_check(buf, len);

    if (r != 0) {
        return r;
    }
    out->buf = buf;
    out->len = len;
    out->count = rd_u32(buf + 8);
    return 0;
}

static void entry_key(const jl_lib_t *lib, uint32_t i,
                      uint32_t *task, uint32_t *case_id)
{
    const uint8_t *p = lib->buf + JUDGE_HDR_LEN + i * JUDGE_ENTRY_LEN;

    *task = rd_u32(p);
    *case_id = rd_u32(p + 4);
}

int jl_lookup(const jl_lib_t *lib, uint32_t task, uint32_t case_id,
              uint8_t *norm, uint8_t sha[32])
{
    uint32_t lo = 0, hi;

    if (lib == NULL || lib->buf == NULL) {
        return -1;
    }
    if (lib->count == 0) {
        return 0;
    }
    hi = lib->count - 1;
    for (;;) {
        uint32_t mid = lo + (hi - lo) / 2;
        uint32_t t, c;

        entry_key(lib, mid, &t, &c);
        if (t < task || (t == task && c < case_id)) {
            if (mid == hi) {
                return 0;
            }
            lo = mid + 1;
        } else if (t > task || (t == task && c > case_id)) {
            if (mid == 0) {
                return 0;
            }
            hi = mid - 1;
        } else {
            const uint8_t *p = lib->buf + JUDGE_HDR_LEN +
                               mid * JUDGE_ENTRY_LEN;

            if (norm != NULL) {
                *norm = p[8];
            }
            if (sha != NULL) {
                memcpy(sha, p + 12, 32);
            }
            return 1;
        }
    }
}

/* ---- normalisation ------------------------------------------------------ */
int jl_normalize(uint8_t kind, const uint8_t *in, uint32_t len,
                 uint8_t *out, uint32_t cap, uint32_t *out_len)
{
    uint32_t i = 0, o = 0, keep = 0;
    int first = 1;

    if (kind == JUDGE_NORM_EXACT) {
        if (len > cap) {
            return -1;
        }
        if (len != 0) {
            memcpy(out, in, len);
        }
        if (out_len != NULL) {
            *out_len = len;
        }
        return 0;
    }
    if (kind != JUDGE_NORM_RSTRIP) {
        return -2;
    }

    /* Every line loses trailing ' ', TAB, CR; trailing empty lines are dropped;
     * lines are joined with '\n'.  Same definition as judge_model.normalize(1)
     * -- including the case where the whole answer normalises to nothing. */
    while (i <= len) {
        uint32_t start = i, end;

        while (i < len && in[i] != '\n') {
            i++;
        }
        end = i;
        while (end > start && (in[end - 1] == ' ' || in[end - 1] == '\t' ||
                               in[end - 1] == '\r')) {
            end--;
        }
        if (!first) {
            if (o >= cap) {
                return -1;
            }
            out[o++] = '\n';
        }
        first = 0;
        if (end > start) {
            uint32_t n = end - start;

            if (o + n > cap) {
                return -1;
            }
            memcpy(out + o, in + start, n);
            o += n;
            keep = o;       /* last non-empty line ends here */
        }
        if (i >= len) {
            break;
        }
        i++;                /* step over the '\n' */
    }
    *out_len = keep;
    return 0;
}

const char *jl_verdict(const jl_lib_t *lib, uint32_t task, uint32_t case_id,
                       const uint8_t *sub, uint32_t len, uint8_t got[32])
{
    uint8_t kind = 0, want[32];
    uint32_t nlen = 0;
    static uint8_t nb[JUDGE_MAX_OUTPUT];

    if (jl_lookup(lib, task, case_id, &kind, want) != 1) {
        /* Not in the library: the submission is judged against nothing, so the
         * hash carried back is the raw submission's -- exactly what
         * judge_model.judge() does on the UNKNOWN branch. */
        ledger_sha256(sub, len, got);
        return "UNKNOWN";
    }
    if (jl_normalize(kind, sub, len, nb, sizeof(nb), &nlen) != 0) {
        ledger_sha256(sub, len, got);
        return "UNKNOWN";
    }
    ledger_sha256(nb, nlen, got);
    return (memcmp(got, want, 32) == 0) ? "PASS" : "FAIL";
}


/* ---- base64 ------------------------------------------------------------- */
static int b64v(char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= 'a' && c <= 'z') return c - 'a' + 26;
    if (c >= '0' && c <= '9') return c - '0' + 52;
    if (c == '+') return 62;
    if (c == '/') return 63;
    return -1;
}

int jl_b64_decode(const char *s, int n, uint8_t *out, int cap)
{
    int i, o = 0;

    if (n <= 0 || (n % 4) != 0) {
        return -1;
    }
    for (i = 0; i < n; i += 4) {
        int v0 = b64v(s[i]), v1 = b64v(s[i + 1]);
        int v2 = (s[i + 2] == '=') ? -2 : b64v(s[i + 2]);
        int v3 = (s[i + 3] == '=') ? -2 : b64v(s[i + 3]);
        int last = (i + 4 == n);

        if (v0 < 0 || v1 < 0 || v2 == -1 || v3 == -1) {
            return -1;
        }
        if ((v2 < 0 || v3 < 0) && !last) {
            return -1;      /* padding only in the final quartet */
        }
        if (v2 < 0 && v3 >= 0) {
            return -1;      /* '=' comes in ones and twos, at the end */
        }
        if (o >= cap) {
            return -1;
        }
        out[o++] = (uint8_t)((v0 << 2) | (v1 >> 4));
        if (v2 >= 0) {
            if (o >= cap) return -1;
            out[o++] = (uint8_t)(((v1 & 0x0f) << 4) | (v2 >> 2));
            if (v3 >= 0) {
                if (o >= cap) return -1;
                out[o++] = (uint8_t)(((v2 & 0x03) << 6) | v3);
            }
        }
    }
    return o;
}

int jl_b64_encode(const uint8_t *in, int n, char *out, int cap)
{
    static const char *A =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    int i, o = 0;

    for (i = 0; i < n; i += 3) {
        uint32_t v = (uint32_t)in[i] << 16;
        int rem = n - i;
        int k;
        char q[4];

        if (rem > 1) v |= (uint32_t)in[i + 1] << 8;
        if (rem > 2) v |= (uint32_t)in[i + 2];
        q[0] = A[(v >> 18) & 63];
        q[1] = A[(v >> 12) & 63];
        q[2] = (rem > 1) ? A[(v >> 6) & 63] : '=';
        q[3] = (rem > 2) ? A[v & 63] : '=';
        for (k = 0; k < 4; k++) {
            if (o >= cap) return -1;
            out[o++] = q[k];
        }
    }
    return o;
}

/* ---- manifest ----------------------------------------------------------- */
void jl_manifest(const uint8_t *lib, uint32_t len, uint8_t out[JUDGE_MAN_LEN])
{
    uint32_t count = (len >= JUDGE_HDR_LEN)
                   ? (len - JUDGE_HDR_LEN) / JUDGE_ENTRY_LEN : 0;

    memset(out, 0, JUDGE_MAN_LEN);
    wr_u32(out, JUDGE_MAN_MAGIC);
    out[4] = JUDGE_LIB_VER;
    wr_u32(out + 8, count);
    ledger_sha256(lib, len, out + 12);
    wr_u32(out + 44, ledger_crc(out, 44));
}

int jl_manifest_check(const uint8_t *man, uint32_t len)
{
    if (man == NULL || len != JUDGE_MAN_LEN) {
        return -1;
    }
    if (rd_u32(man) != JUDGE_MAN_MAGIC || man[4] != JUDGE_LIB_VER) {
        return -2;
    }
    if (rd_u32(man + 44) != ledger_crc(man, 44)) {
        return -3;
    }
    return 0;
}

/* ---- replies ------------------------------------------------------------ */
static void hex32(const uint8_t in[32], char out[65])
{
    static const char *H = "0123456789abcdef";
    int i;

    for (i = 0; i < 32; i++) {
        out[i * 2] = H[in[i] >> 4];
        out[i * 2 + 1] = H[in[i] & 0x0f];
    }
    out[64] = '\0';
}

int jl_reply(char *out, int cap, uint32_t req, uint32_t task, uint32_t case_id,
             const char *verdict, const uint8_t got[32], char judge)
{
    char h[65];
    int n;

    hex32(got, h);
    n = snprintf(out, (size_t)cap, "ASR|%lu|%lu|%lu|%s|%s|%c\n",
                 (unsigned long)req, (unsigned long)task,
                 (unsigned long)case_id, verdict, h, judge);
    if (n <= 0 || n >= cap) {
        return -1;
    }
    return n;
}

int jl_error_reply(char *out, int cap, uint32_t req, uint32_t task,
                   uint32_t case_id, char judge)
{
    static const uint8_t zero[32] = { 0 };

    return jl_reply(out, cap, req, task, case_id, "ERROR", zero, judge);
}

/* ---- the fragment state machine ----------------------------------------- */
void jl_session_init(jl_session_t *s, const jl_lib_t *lib)
{
    memset(s, 0, sizeof(*s));
    s->lib = lib;
    s->judge = 'B';
}

void jl_session_set_judge(jl_session_t *s, char judge)
{
    if (s != NULL && (judge == 'A' || judge == 'B')) {
        s->judge = judge;
    }
}

static int parse_u32(const char *p, uint32_t *out)
{
    uint32_t v = 0;

    if (p == NULL || *p == '\0') {
        return -1;
    }
    for (; *p; p++) {
        if (*p < '0' || *p > '9') {
            return -1;
        }
        if (v > 429496729u) {
            return -1;
        }
        v = v * 10u + (uint32_t)(*p - '0');
    }
    *out = v;
    return 0;
}

/* Split a NUL-terminated line into at most 8 fields. */
static int split_fields(char *buf, char *f[8])
{
    int n = 0;
    char *p = buf;

    f[n++] = p;
    while (*p) {
        if (*p == '|') {
            if (n >= 8) {
                return -1;
            }
            *p = '\0';
            f[n++] = p + 1;
        }
        p++;
    }
    return n;
}

static int finish(jl_session_t *s, char judge, char *out, int cap)
{
    uint32_t req = s->req, task = s->task, case_id = s->case_id;
    uint32_t o = 0, i;
    uint8_t digest[32];
    char hex[65];
    const char *v;
    int r;

    s->active = 0;
    /* Concatenate in fragment order.  Each fragment is copied for its own
     * length out of its own slot, so a short middle fragment shifts the bytes
     * exactly as judge_model's join does. */
    for (i = 0; i < (uint32_t)s->nfrag; i++) {
        uint32_t n = s->frag_len[i];

        memmove(s->buf + o, s->buf + i * JUDGE_CHUNK, n);
        o += n;
    }

    ledger_sha256(s->buf, o, digest);
    hex32(digest, hex);
    if (o != s->length || strcmp(hex, s->sha_hex) != 0) {
        /* Half a submission is not a submission: ERROR, never a verdict on
         * the part that did arrive. */
        return jl_reply(out, cap, req, task, case_id, "ERROR", digest, judge);
    }
    v = jl_verdict(s->lib, task, case_id, s->buf, o, digest);
    r = jl_reply(out, cap, req, task, case_id, v, digest, judge);
    return r;
}

int jl_session_feed(jl_session_t *s, const char *line, int len,
                    char *out, int cap)
{
    char buf[JUDGE_LINE_MAX + 1];
    char *f[8];
    int nf;
    char judge;

    if (s == NULL || line == NULL || out == NULL) {
        return -1;
    }
    judge = s->judge;
    if (len < 0 || len > JUDGE_LINE_MAX) {
        return -1;
    }
    if (len == 0 || line[len - 1] != '\n') {
        return -1;              /* the wire says a frame ends with LF */
    }
    if (len - 1 > JUDGE_LINE_MAX) {
        return -1;
    }
    memcpy(buf, line, (size_t)(len - 1));
    buf[len - 1] = '\0';

    nf = split_fields(buf, f);
    if (nf < 1) {
        return -1;
    }

    if (strcmp(f[0], "ASQ") == 0) {
        uint32_t req, task, case_id, length;
        char old_out[JUDGE_LINE_MAX + 1];
        int have_stale = 0;

        if (nf != 6) {
            return -1;
        }
        if (parse_u32(f[1], &req) != 0 || parse_u32(f[2], &task) != 0 ||
            parse_u32(f[3], &case_id) != 0 || parse_u32(f[4], &length) != 0) {
            return -1;
        }
        if (strlen(f[5]) >= sizeof(s->sha_hex)) {
            return -1;
        }
        if (s->active) {
            /* A new request replaces an unfinished one.  The old one gets
             * ERROR: half a submission must never be graded, and it must not
             * vanish without an answer either. */
            int w = jl_error_reply(old_out, (int)sizeof(old_out), s->req,
                                   s->task, s->case_id, judge);

            if (w > 0) {
                memcpy(out, old_out, (size_t)w + 1);
                have_stale = w;
            }
        }
        s->req = req;
        s->task = task;
        s->case_id = case_id;
        s->length = length;
        memcpy(s->sha_hex, f[5], strlen(f[5]) + 1);
        s->nfrag = 0;
        s->have = 0;
        s->have_mask = 0;
        s->buf_len = 0;
        s->active = 0;
        if (length > JUDGE_MAX_OUTPUT) {
            /* Larger than any case the bank can hold (S2-04 made this a
             * ceiling with headroom).  Refuse now rather than assemble a
             * submission this session has nowhere to keep. */
            int w = jl_error_reply(out, cap, req, task, case_id, judge);

            return w > 0 ? w : -1;
        }
        if (have_stale) {
            return have_stale;
        }
        s->active = 1;
        if (length == 0) {
            return finish(s, judge, out, cap);
        }
        return 0;
    }

    if (strcmp(f[0], "AS1") == 0) {
        uint32_t req, i, n;
        int chunk;
        uint8_t tmp[JUDGE_CHUNK + 8];

        if (nf != 5) {
            return -1;
        }
        if (parse_u32(f[1], &req) != 0 || parse_u32(f[2], &i) != 0 ||
            parse_u32(f[3], &n) != 0) {
            return -1;
        }
        if (!s->active || req != s->req) {
            return -1;
        }
        if (n == 0 || n > (uint32_t)JUDGE_MAX_FRAGS || i >= n) {
            return -1;
        }
        if (s->nfrag == 0) {
            s->nfrag = (int)n;
        } else if (s->nfrag != (int)n) {
            return -1;          /* fragment count changed mid-request */
        }
        chunk = jl_b64_decode(f[4], (int)strlen(f[4]), tmp, (int)sizeof(tmp));
        if (chunk < 0 || chunk > JUDGE_CHUNK) {
            return -1;
        }
        if ((uint32_t)i * JUDGE_CHUNK + (uint32_t)chunk > JUDGE_MAX_OUTPUT) {
            return -1;
        }
        memcpy(s->buf + (size_t)i * JUDGE_CHUNK, tmp, (size_t)chunk);
        s->frag_len[i] = (uint8_t)chunk;
        if ((s->have_mask & (uint16_t)(1u << i)) == 0) {
            s->have_mask |= (uint16_t)(1u << i);
            s->have++;
        }
        if (s->have == s->nfrag) {
            return finish(s, judge, out, cap);
        }
        return 0;
    }

    return -1;      /* not a judge frame */
}

/* ---- the coordinator's pairing rule ------------------------------------- */
int jl_parse_asr(const char *line, int len, uint32_t *req, uint32_t *task,
                 uint32_t *case_id, char verdict[8], uint8_t sha[32],
                 char *judge)
{
    char buf[JUDGE_LINE_MAX + 1];
    char *f[8];
    int nf;

    if (line == NULL || len <= 0 || len > JUDGE_LINE_MAX) {
        return -1;
    }
    if (line[len - 1] == '\n') {
        len--;
    }
    if (len <= 0 || len > JUDGE_LINE_MAX) {
        return -1;
    }
    memcpy(buf, line, (size_t)len);
    buf[len] = '\0';
    nf = split_fields(buf, f);
    if (nf != 7 || strcmp(f[0], "ASR") != 0) {
        return -1;
    }
    if (parse_u32(f[1], req) != 0 || parse_u32(f[2], task) != 0 ||
        parse_u32(f[3], case_id) != 0) {
        return -1;
    }
    if (strlen(f[4]) >= 8 || strlen(f[5]) != 64 ||
        (f[6][0] != 'A' && f[6][0] != 'B') || f[6][1] != '\0') {
        return -1;
    }
    {
        int i;

        for (i = 0; i < 32; i++) {
            int hi = 0, lo = 0, k;

            for (k = 0; k < 2; k++) {
                char c = f[5][i * 2 + k];
                int v = (c >= '0' && c <= '9') ? c - '0'
                      : (c >= 'a' && c <= 'f') ? c - 'a' + 10 : -1;

                if (v < 0) {
                    return -1;
                }
                if (k == 0) {
                    hi = v;
                } else {
                    lo = v;
                }
            }
            sha[i] = (uint8_t)((hi << 4) | lo);
        }
    }
    snprintf(verdict, 8, "%s", f[4]);
    *judge = f[6][0];
    return 0;
}

int jl_pair(char *out, int cap, uint32_t req, uint32_t task, uint32_t case_id,
            const char *v_a, const uint8_t sha_a[32], int have_a,
            const char *v_b, const uint8_t sha_b[32], int have_b)
{
    static const uint8_t zero[32] = { 0 };
    char h[65];
    char fin[JL_FINAL_LEN];

    jl_final_verdict(v_a, sha_a, have_a, v_b, sha_b, have_b, fin);

    if (!have_a && !have_b) {
        return jl_reply(out, cap, req, task, case_id, fin, zero, 'B');
    }
    if (!have_a) {
        return jl_reply(out, cap, req, task, case_id, fin, sha_b, 'B');
    }
    if (!have_b) {
        return jl_reply(out, cap, req, task, case_id, fin, sha_a, 'A');
    }
    if (strcmp(fin, "JUDGE_MISMATCH") != 0) {
        return jl_reply(out, cap, req, task, case_id, fin, sha_a, 'A');
    }
    /* Two judges that disagree.  ASM has no verdict field at all, so no reader
     * can mistake it for a PASS -- and it is never a PASS here either. */
    hex32(sha_a, h);
    {
        int n = snprintf(out, (size_t)cap, "ASM|%lu|%lu|%lu|%s|%s|%s\n",
                         (unsigned long)req, (unsigned long)task,
                         (unsigned long)case_id, v_a, v_b, h);

        return (n > 0 && n < cap) ? n : -1;
    }
}

void jl_final_verdict(const char *v_a, const uint8_t sha_a[32], int have_a,
                      const char *v_b, const uint8_t sha_b[32], int have_b,
                      char out[JL_FINAL_LEN])
{
    if (out == NULL) {
        return;
    }
    if (!have_a || !have_b) {
        snprintf(out, JL_FINAL_LEN, "ERROR");
        return;
    }
    if (strcmp(v_a, v_b) == 0 && memcmp(sha_a, sha_b, 32) == 0) {
        snprintf(out, JL_FINAL_LEN, "%s", v_a);
        return;
    }
    snprintf(out, JL_FINAL_LEN, "JUDGE_MISMATCH");
}

/* ---- upload / index sync ------------------------------------------------ */
void jl_up_init(jl_up_t *u, uint8_t *buf, uint32_t cap)
{
    memset(u, 0, sizeof(*u));
    u->buf = buf;
    u->cap = cap;
}

static int hex64_ok(const char *s)
{
    int i;

    if (s == NULL || strlen(s) != 64) {
        return 0;
    }
    for (i = 0; i < 64; i++) {
        char c = s[i];

        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
            return 0;
        }
    }
    return 1;
}

int jl_up_feed(jl_up_t *u, const char *line, int len, int allow_asu)
{
    char tmp[JUDGE_LINE_MAX + 1];
    char *f[8];
    int nf;

    if (u == NULL || line == NULL || u->buf == NULL) {
        return JL_UP_ERR;
    }
    if (len <= 0 || len > JUDGE_LINE_MAX || line[len - 1] != '\n') {
        return JL_UP_ERR;
    }
    memcpy(tmp, line, (size_t)(len - 1));
    tmp[len - 1] = '\0';
    nf = split_fields(tmp, f);
    if (nf < 1) {
        return JL_UP_ERR;
    }

    if (strcmp(f[0], "ASU") == 0 || strcmp(f[0], "ASS") == 0) {
        uint32_t bank, n;
        int is_asu = (f[0][2] == 'U');

        /* A has exactly one peer (the coordinator), and only B's ASS may
         * cross it.  An ASU reaching A is someone else posing as the Mac. */
        if (is_asu && !allow_asu) {
            return JL_UP_ERR;
        }
        if (nf != 4) {
            return JL_UP_ERR;
        }
        if (parse_u32(f[1], &bank) != 0 || parse_u32(f[2], &n) != 0) {
            return JL_UP_ERR;
        }
        if (!hex64_ok(f[3])) {
            return JL_UP_ERR;
        }

        /* A new header replaces the half-assembled one: bytes from two banks
         * must never be joined. */
        u->active = 0;
        u->bank   = bank;
        u->length = n;
        memcpy(u->sha_hex, f[3], 65);
        u->nfrag  = 0;
        u->have   = 0;
        u->bytes  = 0;
        memset(u->seen, 0, sizeof(u->seen));

        if (n > u->cap || n > JUDGE_LIB_MAX) {
            return JL_UP_FULL;
        }
        u->active = 1;
        if (n == 0) {
            u->active = 0;      /* an empty image: complete, the caller refuses */
            return JL_UP_DONE;
        }
        return JL_UP_MORE;
    }

    if (strcmp(f[0], "AS2") == 0) {
        uint32_t bank, idx, nfrag;
        uint8_t  chunk[JUDGE_CHUNK + 8];
        int      n, bit;

        if (!u->active || nf != 5) {
            return JL_UP_ERR;
        }
        if (parse_u32(f[1], &bank) != 0 || parse_u32(f[2], &idx) != 0 ||
            parse_u32(f[3], &nfrag) != 0) {
            return JL_UP_ERR;
        }
        if (bank != u->bank || nfrag == 0 || nfrag > JL_MAX_FRAGS || idx >= nfrag) {
            return JL_UP_ERR;
        }
        n = jl_b64_decode(f[4], (int)strlen(f[4]), chunk, (int)sizeof(chunk));
        if (n < 0 || n > JUDGE_CHUNK) {
            return JL_UP_ERR;
        }
        if ((uint64_t)idx * JUDGE_CHUNK + (uint64_t)n > u->length) {
            return JL_UP_ERR;   /* past the length the header promised */
        }
        /* Set the shape only once the fragment itself proved acceptable: a
         * refused frame must not leave the session believing a new shape. */
        if (u->nfrag == 0) {
            u->nfrag = nfrag;
        } else if (u->nfrag != nfrag) {
            return JL_UP_ERR;   /* the shape cannot change mid-transfer */
        }
        memcpy(u->buf + (size_t)idx * JUDGE_CHUNK, chunk, (size_t)n);

        /* A retransmitted fragment overwrites the same bytes; it is not a new
         * one, and counting it twice would let a lost fragment hide behind a
         * duplicate. */
        bit = (int)idx;
        if ((u->seen[bit >> 3] & (1u << (bit & 7))) == 0) {
            u->seen[bit >> 3] |= (uint8_t)(1u << (bit & 7));
            u->have++;
            u->bytes += (uint32_t)n;
        }
        if (u->have == u->nfrag) {
            u->active = 0;
            return JL_UP_DONE;
        }
        return JL_UP_MORE;
    }

    return JL_UP_ERR;
}

int jl_up_check(const jl_up_t *u)
{
    uint8_t d[32];
    char    hex[65];

    if (u == NULL || u->buf == NULL || u->bytes != u->length) {
        return -1;
    }
    ledger_sha256(u->buf, u->length, d);
    hex32(d, hex);
    return strcmp(hex, u->sha_hex) == 0 ? 0 : -1;
}

uint32_t jl_up_count(const uint8_t *buf, uint32_t len)
{
    if (buf == NULL || len < JUDGE_HDR_LEN) {
        return 0;
    }
    return rd_u32(buf + 8);
}

int jl_status(char *out, int cap, char unit, int ready, uint32_t count,
              const uint8_t sha[32])
{
    static const uint8_t zero[32] = { 0 };
    char h[65];
    int  n;

    hex32(sha != NULL ? sha : zero, h);
    n = snprintf(out, (size_t)cap, "ASL|%c|%d|%lu|%s\n", unit, ready ? 1 : 0,
                 (unsigned long)count, h);
    return (n > 0 && n < cap) ? n : -1;
}

int jl_asv(char *out, int cap, char unit, uint32_t count,
           const uint8_t *buf, uint32_t n)
{
    uint8_t d[32];
    char    h[65];
    int     w;

    if (buf == NULL && n != 0) {
        return -1;
    }
    ledger_sha256(buf, n, d);
    hex32(d, h);
    w = snprintf(out, (size_t)cap, "ASV|%c|%lu|%lu|%s\n", unit,
                 (unsigned long)count, (unsigned long)n, h);
    return (w > 0 && w < cap) ? w : -1;
}


