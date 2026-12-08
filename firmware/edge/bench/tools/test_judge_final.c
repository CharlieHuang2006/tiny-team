/*
 * test_judge_final -- the S2-07 frame, compiled on the Mac and replayed
 * against the vectors the Python model froze.
 *
 * What this proves: judge_final.c (the code that runs on B and on the
 * coordinator) agrees with code/judge_final_model.py byte for byte on the
 * frame, the record payload, the receipt and the spoof rule -- and that both
 * refuse exactly the cases the model refuses.  The other half of the evidence
 * is the real chain (S2-07-chain-vs-jsonl.txt): 150 labels, 150 records.
 *
 *   python3 tools/gen_judge_final_vectors.py
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I main \
 *      -o /tmp/test_judge_final main/judge_final.c \
 *      tools/test_judge_final.c && /tmp/test_judge_final
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "judge_final.h"
#include "judge_final_vectors.h"

static int s_fail;

static void check(int cond, const char *what)
{
    if (!cond) {
        printf("FAIL %s\n", what);
        s_fail++;
    }
}

static void hex_to_bytes(const char *hex, uint8_t out[32])
{
    int i;

    for (i = 0; i < 32; i++) {
        char pair[3];

        pair[0] = hex[i * 2];
        pair[1] = hex[i * 2 + 1];
        pair[2] = '\0';
        out[i] = (uint8_t)strtoul(pair, NULL, 16);
    }
}

/* vector i: accepted -> build the line, parse it back, payload must match */
static void case_build_parse(const jfv_t *v)
{
    uint8_t  got[32];
    char     line[JF_LINE_MAX + 1];
    char     payload[192];
    jf_rec_t rec;
    int      n;

    hex_to_bytes(v->got_hex, got);
    n = jf_build_final(line, (int)sizeof(line), (uint32_t)v->req,
                       (uint32_t)v->task, (uint32_t)v->case_id, v->va, v->vb,
                       v->final_v, got);
    if (!v->ok) {
        check(n < 0, v->name);
        return;
    }
    if (n <= 0) {
        printf("FAIL %s: built %d\n", v->name, n);
        s_fail++;
        return;
    }
    line[n] = '\0';
    {
        char want[256];

        snprintf(want, sizeof(want), "%s\n", v->line);
        if (strcmp(line, want) != 0) {
            printf("FAIL %s: line %s != %s\n", v->name, line, want);
            s_fail++;
            return;
        }
    }
    if (jf_parse_final(line, n, &rec) != 0) {
        printf("FAIL %s: parse refused its own build\n", v->name);
        s_fail++;
        return;
    }
    if (jf_payload(payload, (int)sizeof(payload), &rec) <= 0 ||
        strcmp(payload, v->payload) != 0) {
        printf("FAIL %s: payload %s != %s\n", v->name, payload, v->payload);
        s_fail++;
        return;
    }
    if (rec.req != (uint32_t)v->req || rec.task != (uint32_t)v->task ||
        rec.case_id != (uint32_t)v->case_id ||
        strcmp(rec.final_v, v->final_v) != 0 ||
        memcmp(rec.got, got, 32) != 0) {
        printf("FAIL %s: parsed fields differ\n", v->name);
        s_fail++;
    }
}

/* The parser must also refuse the same inputs the builder refuses. */
static void case_parse_refusals(void)
{
    static const char *bad[] = {
        "ASF|1|1|1|PASS|PASS|PASS|",                          /* no hash  */
        "ASF|1|1|1|PASS|PASS|PASS|00112233445566778899aabbccddeeff"
        "00112233445566778899aabbccddeeff|extra",             /* 9 fields */
        "ASF|1|1|1|-|-|ERROR|00112233445566778899aabbccddeeff"
        "00112233445566778899aabbccddeeff",                   /* both -   */
        "ASF|1|1|1|-|PASS|PASS|00112233445566778899aabbccddeeff"
        "00112233445566778899aabbccddeeff",                   /* - + PASS */
        "ASF|007|1|1|PASS|PASS|PASS|00112233445566778899aabbccddeeff"
        "00112233445566778899aabbccddeeff",                   /* leading 0*/
    };
    int i;

    for (i = 0; i < (int)(sizeof(bad) / sizeof(bad[0])); i++) {
        char     buf[256];
        jf_rec_t rec;
        int      n = snprintf(buf, sizeof(buf), "%s\n", bad[i]);

        if (jf_parse_final(buf, n, &rec) == 0) {
            printf("FAIL parser accepted: %s\n", bad[i]);
            s_fail++;
        }
        /* without the LF it is not a wire line either */
        if (jf_parse_final(buf, n - 1, &rec) == 0) {
            printf("FAIL parser accepted a line with no LF\n");
            s_fail++;
        }
    }
}

static void case_receipts(void)
{
    int i;

    for (i = 0; i < JFR_COUNT; i++) {
        const jfr_t *v = &JFR[i];
        char         line[JF_LINE_MAX + 1];
        uint32_t     req = 0;
        long         seq = 12345;
        int          n = jf_build_receipt(line, (int)sizeof(line),
                                          (uint32_t)v->req, v->seq);

        if (n <= 0) {
            printf("FAIL receipt %s: build %d\n", v->name, n);
            s_fail++;
            continue;
        }
        line[n - 1] = '\0';
        if (strcmp(line, v->line) != 0) {
            printf("FAIL receipt %s: %s != %s\n", v->name, line, v->line);
            s_fail++;
            continue;
        }
        line[n - 1] = '\n';
        if (jf_parse_receipt(line, n, &req, &seq) != 0 ||
            req != (uint32_t)v->req || seq != v->seq) {
            printf("FAIL receipt %s: parsed %lu/%ld want %lu/%ld\n", v->name,
                   (unsigned long)req, seq, v->req, v->seq);
            s_fail++;
        }
    }
    /* a receipt with an unknown tag or trailing junk is not a receipt */
    {
        uint32_t req;
        long     seq;

        check(jf_parse_receipt("ASFR|1|2|x\n", 11, &req, &seq) != 0,
              "receipt trailing junk");
        check(jf_parse_receipt("ASFX|1|2\n", 9, &req, &seq) != 0,
              "receipt wrong tag");
    }
}

static void case_spoof(void)
{
    int i;

    for (i = 0; i < JFS_COUNT; i++) {
        check(jf_console_spoof(JF_SPOOF[i], (int)strlen(JF_SPOOF[i])) == 1,
              JF_SPOOF[i]);
    }
    for (i = 0; i < JFN_COUNT; i++) {
        check(jf_console_spoof(JF_NOT_SPOOF[i],
                               (int)strlen(JF_NOT_SPOOF[i])) == 0,
              JF_NOT_SPOOF[i]);
    }
}

static void case_dedup(void)
{
    jf_dedup_t d;
    int        i;

    jf_dedup_init(&d);
    check(jf_dedup_lookup(&d, 42) < 0, "fresh table: 42 unknown");
    jf_dedup_put(&d, 42, 5000);
    check(jf_dedup_lookup(&d, 42) == 5000, "42 -> 5000");
    jf_dedup_put(&d, 43, 5001);
    check(jf_dedup_lookup(&d, 42) == 5000, "42 survives a second insert");
    for (i = 0; i < JF_DEDUP_SLOTS - 2; i++) {
        jf_dedup_put(&d, (uint32_t)(1000 + i), 1);
    }
    check(jf_dedup_lookup(&d, 42) == 5000, "42 still inside the history");
    jf_dedup_put(&d, 9999, 7);          /* the ring turns over: 42 is evicted */
    check(jf_dedup_lookup(&d, 42) < 0, "evicted 42 is unknown again");
}

int main(void)
{
    int i;

    for (i = 0; i < JFV_COUNT; i++) {
        case_build_parse(&JFV[i]);
    }
    case_parse_refusals();
    case_receipts();
    case_spoof();
    case_dedup();

    if (s_fail != 0) {
        printf("%d FAILURES\n", s_fail);
        return 1;
    }
    printf("ok: %d frame vectors, %d receipts, %d spoof, %d normal, dedup\n",
           JFV_COUNT, JFR_COUNT, JFS_COUNT, JFN_COUNT);
    return 0;
}
