/*
 * test_mt_final -- the S2-10 double-run frame, compiled on the Mac and replayed
 * against the vectors the Python model froze.
 *
 * What this proves: mt_final.c (the code that runs on B and on the coordinator)
 * agrees with code/task_pair.py byte for byte on the MTF/MTX frame, the record
 * payload and the receipt -- and that both refuse exactly the cases the model
 * refuses.  The other half of the evidence is the real chain
 * (S2-10-chain-vs-jsonl.txt): 282 rows, 282 records.
 *
 *   python3 tools/gen_mt_final_vectors.py
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I main \
 *      -o /tmp/test_mt_final main/mt_final.c \
 *      tools/test_mt_final.c && /tmp/test_mt_final
 */
#include <stdio.h>
#include <string.h>

#include "mt_final.h"
#include "mt_final_vectors.h"

static int s_fail;

static void check(int cond, const char *what, const char *name)
{
    if (!cond) {
        printf("FAIL %s [%s]\n", what, name);
        s_fail++;
    }
}

/* A refused vector still has to be refused by the parser: build the line the
 * naive caller would have written and demand rejection. */
static void refused_parse(const mtfv_t *v)
{
    char line[MT_LINE_MAX + 1];
    mt_rec_t r;
    int n = snprintf(line, sizeof(line), "MTF|%lu|%lu|%s|%s|%s|%s|%s\n",
                     v->task, v->case_id, v->final_v, v->va, v->vb, v->got_hex,
                     v->run);

    if (n <= 0 || n > MT_LINE_MAX) {
        return;                 /* the caller could not even write it */
    }
    check(mt_parse_final(line, n, &r) != 0, "parser accepted a refused line",
          v->name);
}

int main(void)
{
    int i;

    /* S2-11 item 4: MTU may name the dispatch; only 16 lowercase hex is a run
     * id, because MTFR/MTF carry the same field and the Mac matches on it. */
    {
        int fails = 0;
        const char *good[] = {"00112233445566aa", "ffffffffffffffff",
                              "0123456789abcdef"};
        const char *bad[] = {"", "00112233445566a", "00112233445566AAA",
                             "00112233445566ag", "00112233445566aa "};
        size_t k;

        for (k = 0; k < sizeof(good) / sizeof(good[0]); k++) {
            if (!mt_run_ok(good[k])) {
                printf("FAIL run id refused: %s\n", good[k]);
                fails++;
            }
        }
        for (k = 0; k < sizeof(bad) / sizeof(bad[0]); k++) {
            if (mt_run_ok(bad[k])) {
                printf("FAIL run id accepted: [%s]\n", bad[k]);
                fails++;
            }
        }
        if (fails) {
            return fails;
        }
        printf("run id: 8 cases ok\n");
    }

    for (i = 0; i < MTFV_N; i++) {
        const mtfv_t *v = &mtfv[i];
        char out[MT_LINE_MAX + 1];
        char pay[MT_LINE_MAX + 1];
        char want[MT_LINE_MAX + 1];
        mt_rec_t r;
        int n;

        if (!v->ok) {
            check(mt_build_final(out, (int)sizeof(out), (uint32_t)v->task,
                                 (uint32_t)v->case_id, v->final_v, v->va,
                                 v->vb, v->got_hex, v->run) < 0,
                  "builder accepted a refused frame", v->name);
            refused_parse(v);
            continue;
        }
        n = mt_build_final(out, (int)sizeof(out), (uint32_t)v->task,
                           (uint32_t)v->case_id, v->final_v, v->va, v->vb,
                           v->got_hex, v->run);
        check(n == (int)strlen(v->frame) && strcmp(out, v->frame) == 0,
              "MTF bytes differ from the model", v->name);
        n = mt_build_result(out, (int)sizeof(out), (uint32_t)v->task,
                            (uint32_t)v->case_id, v->final_v, v->va, v->vb,
                            v->got_hex, v->run);
        snprintf(want, sizeof(want), "MTX|%s", v->frame + 4);
        check(n == (int)strlen(want) && strcmp(out, want) == 0,
              "MTX must be the MTF body under another tag", v->name);
        n = mt_parse_final(v->frame, (int)strlen(v->frame), &r);
        check(n == 0, "parser refused a vector the model built", v->name);
        if (n == 0) {
            check(r.task == (uint32_t)v->task &&
                  r.case_id == (uint32_t)v->case_id,
                  "ids came back changed", v->name);
            check(strcmp(r.final_v, v->final_v) == 0 &&
                  strcmp(r.va, v->va) == 0 && strcmp(r.vb, v->vb) == 0 &&
                  strcmp(r.got_hex, v->got_hex) == 0 &&
                  strcmp(r.run, v->run) == 0,
                  "fields came back changed", v->name);
            n = mt_payload(pay, (int)sizeof(pay), &r);
            check(n == (int)strlen(v->payload) && strcmp(pay, v->payload) == 0,
                  "record payload differs from the model", v->name);
        }
    }

    for (i = 0; i < MTRV_N; i++) {
        const mtrv_t *v = &mtrv[i];
        char out[MT_LINE_MAX + 1];
        char run[MT_RUN_HEX + 1];
        uint32_t task = 0, case_id = 0;
        long seq = 0;
        int n = mt_build_receipt(out, (int)sizeof(out), (uint32_t)v->task,
                                 (uint32_t)v->case_id, v->run, v->seq);

        check(n == (int)strlen(v->frame) && strcmp(out, v->frame) == 0,
              "receipt bytes differ from the model", v->name);
        n = mt_parse_receipt(v->frame, (int)strlen(v->frame), &task, &case_id,
                             run, &seq);
        check(n == 0, "receipt refused", v->name);
        if (n == 0) {
            check(task == (uint32_t)v->task &&
                  case_id == (uint32_t)v->case_id && seq == v->seq &&
                  strcmp(run, v->run) == 0,
                  "receipt fields came back changed", v->name);
        }
    }

    /* The console is the Mac's port: these can only come from the board side. */
    check(mt_console_spoof("MTF|1|1|PASS|PASS|PASS|-\n", 26) == 1,
          "serial MTF is not treated as a spoof", "spoof");
    check(mt_console_spoof("MTFR|1|1|0123456789abcdef|7\n", 32) == 1,
          "serial MTFR is not treated as a spoof", "spoof");
    check(mt_console_spoof("MTR|1|1|PASS|-|-|0|0|0|-\n", 28) == 1,
          "serial MTR is not treated as a spoof", "spoof");
    check(mt_console_spoof("MTB|1|1|0|1|AAAA\n", 19) == 1,
          "serial MTB is not treated as a spoof", "spoof");
    check(mt_console_spoof("MTX|1|1|PASS|PASS|PASS|-\n", 26) == 1,
          "serial MTX is not treated as a spoof", "spoof");
    check(mt_console_spoof("MTU|1|24|abcdef\n", 17) == 0,
          "a task header must still reach the boards", "spoof");
    check(mt_console_spoof("MCS|1|1|0|1|AAAA\n", 19) == 0,
          "a case shard must still reach the boards", "spoof");

    /* One record per (task, case, run, payload): a retry of the same result
     * writes nothing, a different result for the same run does -- that is the
     * RUN_MISMATCH injection, and keying on the request alone silently kept the
     * old verdict on the card (2 of 10 injections). */
    {
        mt_dedup_t d;
        const char *pay1 = "1|2|PASS|PASS|PASS|aa|0123456789abcdef";
        const char *pay2 = "1|2|RUN_MISMATCH|PASS|FAIL|aa|0123456789abcdef";
        uint32_t p1 = mt_pay32(pay1, (int)strlen(pay1));
        uint32_t p2 = mt_pay32(pay2, (int)strlen(pay2));

        mt_dedup_init(&d);
        check(mt_dedup_lookup(&d, 1, 2, "0123456789abcdef", p1) < 0,
              "empty table returned a seq", "dedup");
        mt_dedup_put(&d, 1, 2, "0123456789abcdef", p1, 41);
        check(mt_dedup_lookup(&d, 1, 2, "0123456789abcdef", p1) == 41,
              "same result lost its seq", "dedup");
        check(mt_dedup_lookup(&d, 1, 2, "0123456789abcdef", p2) < 0,
              "a different result was deduped away", "dedup");
        check(mt_dedup_lookup(&d, 1, 2, "fedcba9876543210", p1) < 0,
              "another solution reused a seq", "dedup");
        check(mt_dedup_lookup(&d, 2, 2, "0123456789abcdef", p1) < 0,
              "another task reused a seq", "dedup");
        check(p1 != p2, "two payloads hashed the same", "dedup");
    }

    printf("%s: %d vectors, %d receipts, %d failure(s)\n",
           s_fail ? "FAILED" : "OK", MTFV_N, MTRV_N, s_fail);
    return s_fail ? 1 : 0;
}

