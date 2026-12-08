#include "coded_op.h"

#include <stdio.h>
#include <string.h>

static const char HEXD[] = "0123456789abcdef";

/* ---------------------------------------------------------------- helpers */

const char *co_err_name(int err)
{
    switch (err) {
    case CO_OK:            return "OK";
    case CO_E_CAP_MISSING: return "E_CAP_MISSING";
    case CO_E_BAD_ARG:     return "E_BAD_ARG";
    default:               return "E_INTERNAL";
    }
}

uint16_t co_crc16(const void *data, size_t n)
{
    const unsigned char *p = (const unsigned char *)data;
    uint16_t crc = 0xFFFF;

    for (size_t i = 0; i < n; i++) {
        crc ^= (uint16_t)((uint16_t)p[i] << 8);
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x1021u)
                                  : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

uint32_t co_crc32(const void *data, size_t n)
{
    const unsigned char *p = (const unsigned char *)data;
    uint32_t crc = 0xFFFFFFFFu;

    for (size_t i = 0; i < n; i++) {
        crc ^= p[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 1u) ? ((crc >> 1) ^ 0xEDB88320u) : (crc >> 1);
        }
    }
    return crc ^ 0xFFFFFFFFu;
}

/* Pointer just past `"key":` (and any spaces), or NULL if the key is absent.
 * The search is on the exact quoted key, so "n" cannot match "nn". */
static const char *find_value(const char *line, const char *key)
{
    char   pat[8];
    size_t kl = strlen(key);

    if (kl + 3 > sizeof(pat)) {
        return NULL;
    }
    pat[0] = '"';
    memcpy(pat + 1, key, kl);
    pat[kl + 1] = '"';
    pat[kl + 2] = '\0';

    const char *p = strstr(line, pat);
    if (p == NULL) {
        return NULL;
    }
    p += kl + 2;
    while (*p == ' ') {
        p++;
    }
    if (*p != ':') {
        return NULL;
    }
    p++;
    while (*p == ' ') {
        p++;
    }
    return p;
}

static int get_int(const char *line, const char *key, long *out)
{
    const char *p = find_value(line, key);
    int         sign = 1;

    if (p == NULL) {
        return 0;
    }
    if (*p == '-') {
        sign = -1;
        p++;
    }
    if (*p < '0' || *p > '9') {
        return 0;
    }
    long v = 0;
    while (*p >= '0' && *p <= '9') {
        if (v > 100000000L) {
            return 0;
        }
        v = v * 10 + (*p - '0');
        p++;
    }
    *out = sign * v;
    return 1;
}

static int get_str(const char *line, const char *key, char *out, size_t outsz)
{
    const char *p = find_value(line, key);
    size_t      i = 0;

    if (p == NULL || *p != '"') {
        return 0;
    }
    p++;
    while (*p != '"' && *p != '\0') {
        if (i + 1 >= outsz) {
            return 0;
        }
        out[i++] = *p++;
    }
    if (*p != '"') {
        return 0;
    }
    out[i] = '\0';
    return 1;
}

static int hex_val(char c)
{
    if (c >= '0' && c <= '9') {
        return c - '0';
    }
    if (c >= 'a' && c <= 'f') {
        return c - 'a' + 10;
    }
    if (c >= 'A' && c <= 'F') {
        return c - 'A' + 10;
    }
    return -1;
}


/* Decode a quoted hex string of exactly `want` cells (4 hex digits each).
 * `want` is exact: a short or long string is a malformed request, not a
 * licence to read whatever follows it in the buffer. */
static int get_hex_cells(const char *line, const char *key, unsigned *out,
                         unsigned want, unsigned max)
{
    char        str[CO_MAX_CELLS * 4 + 8];
    const char *p;
    unsigned    i;

    if (want > max) {
        return 0;
    }
    if (!get_str(line, key, str, sizeof(str))) {
        return 0;
    }
    if (strlen(str) != (size_t)want * 4u) {
        return 0;
    }
    p = str;
    for (i = 0; i < want; i++) {
        unsigned v = 0;
        for (int k = 0; k < 4; k++) {
            int d = hex_val(p[k]);
            if (d < 0) {
                return 0;
            }
            v = (v << 4) | (unsigned)d;
        }
        if (v >= CO_P) {
            return 0;
        }
        out[i] = v;
        p += 4;
    }
    return 1;
}

/* Decode a quoted hex string of arbitrary even length into bytes. */
static int get_hex_bytes(const char *line, const char *key, unsigned char *out,
                         unsigned *len, unsigned max)
{
    char        str[CO_MAX_BYTES * 2 + 4];
    const char *p;
    size_t      sl;

    if (!get_str(line, key, str, sizeof(str))) {
        return 0;
    }
    sl = strlen(str);
    if ((sl & 1u) != 0u || sl / 2u > max) {
        return 0;
    }
    p = str;
    for (size_t i = 0; i < sl / 2u; i++) {
        int hi = hex_val(p[0]);
        int lo = hex_val(p[1]);
        if (hi < 0 || lo < 0) {
            return 0;
        }
        out[i] = (unsigned char)((hi << 4) | lo);
        p += 2;
    }
    *len = (unsigned)(sl / 2u);
    return 1;
}

/* ----------------------------------------------------------------- parse */

int co_parse(const char *line, co_req_t *req)
{
    long v = 0;

    memset(req, 0, sizeof(*req));
    req->err = CO_OK;

    if (line == NULL || line[0] != '{') {
        req->err = CO_E_BAD_ARG;
        return req->err;
    }

    if (get_int(line, "i", &v)) {
        req->id = (int)v;
    } else {
        req->err = CO_E_BAD_ARG;
    }
    if (get_int(line, "r", &v)) {
        req->shard = (int)v;
    }
    if (get_int(line, "f", &v)) {
        req->fault = (int)v;
    }
    if (get_int(line, "d", &v)) {
        req->drop = (int)v;
    }
    if (get_int(line, "y", &v)) {
        req->delay_ms = (int)v;
    }

    if (!get_str(line, "o", req->op, sizeof(req->op))) {
        req->err = CO_E_BAD_ARG;
        return req->err;
    }
    req->have_op = 1;

    if (strcmp(req->op, "mv") == 0) {
        long w = 0, n = 0;

        if (!get_int(line, "w", &w) || !get_int(line, "n", &n) ||
            w <= 0 || n <= 0 || (unsigned)w > CO_MAX_CELLS ||
            (unsigned)n > CO_MAX_CELLS ||
            (unsigned)w * (unsigned)n > CO_MAX_CELLS) {
            req->err = CO_E_BAD_ARG;
            return req->err;
        }
        req->w = (unsigned)w;
        req->n = (unsigned)n;
        if (!get_hex_cells(line, "M", req->m, req->w * req->n, CO_MAX_CELLS) ||
            !get_hex_cells(line, "v", req->v, req->n, CO_MAX_CELLS)) {
            req->err = CO_E_BAD_ARG;
        }
        return req->err;
    }

    if (strcmp(req->op, "crc") == 0) {
        if (!get_hex_bytes(line, "v", req->payload, &req->plen, CO_MAX_BYTES)) {
            req->err = CO_E_BAD_ARG;
        }
        return req->err;
    }

    /* A capability the board does not have is not a bad request, and it is
     * never answered with a made-up number. */
    req->err = CO_E_CAP_MISSING;
    return req->err;
}



/* ------------------------------------------------------------------- run */

static void hex4(char *dst, unsigned v)
{
    dst[0] = HEXD[(v >> 12) & 0xFu];
    dst[1] = HEXD[(v >> 8) & 0xFu];
    dst[2] = HEXD[(v >> 4) & 0xFu];
    dst[3] = HEXD[v & 0xFu];
}

static int err_reply(const co_req_t *req, int err, char *out, size_t outsz)
{
    int n = snprintf(out, outsz,
                     "{\"k\":\"r\",\"i\":%d,\"r\":%d,\"s\":\"err\",\"e\":{\"c\":\"%s\"}}",
                     req->id, req->shard, co_err_name(err));

    return (n > 0 && (size_t)n < outsz) ? n : -1;
}

int co_run(const co_req_t *req, char *out, size_t outsz)
{
    char     vhex[CO_MAX_CELLS * 4 + 1];
    size_t   vlen = 0;
    uint16_t csum;
    int      n;

    if (req->err != CO_OK) {
        return err_reply(req, req->err, out, outsz);
    }

    if (strcmp(req->op, "mv") == 0) {
        for (unsigned j = 0; j < req->w; j++) {
            uint64_t acc = 0;

            for (unsigned k = 0; k < req->n; k++) {
                acc += (uint64_t)req->m[j * req->n + k] * (uint64_t)req->v[k];
                acc %= CO_P;
            }
            hex4(vhex + vlen, (unsigned)acc);
            vlen += 4;
        }
    } else if (strcmp(req->op, "crc") == 0) {
        uint32_t c = co_crc32(req->payload, req->plen);

        for (int k = 3; k >= 0; k--) {
            unsigned byte = (unsigned)((c >> (8 * k)) & 0xFFu);

            vhex[vlen++] = HEXD[byte >> 4];
            vhex[vlen++] = HEXD[byte & 0xFu];
        }
    } else {
        return err_reply(req, CO_E_CAP_MISSING, out, outsz);
    }
    vhex[vlen] = '\0';

    /* The checksum is over the ASCII of the value field, so a host can verify
     * it without agreeing on any binary layout. */
    csum = co_crc16(vhex, vlen);

    if (req->fault == 1 || req->fault == 2) {
        /* Flip the low bit of the last hex digit.  f=1 keeps the checksum of
         * the true value (the answer contradicts itself: detectable), f=2
         * recomputes it over the wrong value (a self-consistent lie). */
        vhex[vlen - 1] = HEXD[hex_val(vhex[vlen - 1]) ^ 1];
        if (req->fault == 2) {
            csum = co_crc16(vhex, vlen);
        }
    }

    n = snprintf(out, outsz,
                 "{\"k\":\"r\",\"i\":%d,\"r\":%d,\"s\":\"ok\",\"v\":\"%s\",\"c\":\"%04x\"}",
                 req->id, req->shard, vhex, (unsigned)csum);
    return (n > 0 && (size_t)n < outsz) ? n : -1;
}
