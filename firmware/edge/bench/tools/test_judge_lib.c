/*
 * test_judge_lib -- the board's judge, compiled on the Mac and replayed
 * against the 25 S2-04 vectors.
 *
 * What this proves: judge_lib.c (the code that will run on both S3s) agrees
 * with code/judge_model.py byte for byte on the library format, the two
 * normalisations, the fragment state machine, and every reply line.  It is the
 * host half of "向量 100% 逐字节一致"; the other half is the same vectors sent
 * over the real link in S2-05.
 *
 *   python3 tools/gen_judge_vectors.py
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I main \
 *      -o /tmp/test_judge_lib main/judge_lib.c main/ledger.c \
 *      tools/test_judge_lib.c && /tmp/test_judge_lib
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "judge_lib.h"
#include "judge_vectors.h"

static int hexval(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static int unhex(const char *s, uint8_t *out, int cap)
{
    int n = 0;

    while (s[0] && s[1]) {
        int hi = hexval(s[0]), lo = hexval(s[1]);
        if (hi < 0 || lo < 0 || n >= cap) return -1;
        out[n++] = (uint8_t)((hi << 4) | lo);
        s += 2;
    }
    return n;
}

int main(void)
{
    static uint8_t lib[JUDGE_LIB_MAX];
    int fails = 0;

    for (int c = 0; c < JV_COUNT; c++) {
        const jv_case_t *v = &JV[c];
        int n = unhex(v->lib_hex, lib, (int)sizeof(lib));
        jl_session_t s;
        jl_lib_t lv;
        char reply[JUDGE_LINE_MAX];
        int got = 0, rejected = 0;
        int bad = 0;

        if (n < 0) {
            printf("FAIL %-40s bad lib hex\n", v->name);
            fails++;
            continue;
        }
        if (jl_lib_open(lib, (uint32_t)n, &lv) != 0) {
            printf("FAIL %-40s library refused\n", v->name);
            fails++;
            continue;
        }
        jl_session_init(&s, &lv);
        for (int i = 0; i < v->nframes; i++) {
            int r = jl_session_feed(&s, v->frames[i], (int)strlen(v->frames[i]),
                                    reply, (int)sizeof(reply));
            if (r < 0) {
                rejected++;
                continue;
            }
            if (r > 0) {
                if (got) {
                    printf("FAIL %-40s second reply\n", v->name);
                    bad = 1;
                }
                got = r;
                reply[got] = '\0';
            }
        }

        if (v->reply == NULL) {
            /* The model refuses these outright: no verdict may come out. */
            if (got || !rejected) {
                printf("FAIL %-40s expected a refusal, got %d replies "
                       "(%d rejected frames)\n", v->name, got ? 1 : 0, rejected);
                bad = 1;
            }
        } else if (v->inject_judge) {
            /* Two judges, one of them deliberately wrong: the expected line is
             * what the *coordinator* composes.  jl_pair is the same function
             * the coordinator runs, so this checks the pairing rule too. */
            uint32_t q_req = 0, q_task = 0, q_case = 0;
            char va[8], vb[8];
            uint8_t sha[32];
            char pa[JUDGE_LINE_MAX], pb[JUDGE_LINE_MAX];
            char want[JUDGE_LINE_MAX];
            int n;

            if (jl_parse_asr(reply, got, &q_req, &q_task, &q_case, va, sha, &pb[0]) != 0) {
                printf("FAIL %-40s base reply does not parse\n", v->name);
                bad = 1;
                goto report;
            }
            snprintf(pa, sizeof(pa), "%s", va);
            snprintf(vb, sizeof(vb), "%s", va);
            if (v->inject_judge == 'A') {
                snprintf(pa, sizeof(pa), "%s", v->inject_verdict);
            } else {
                snprintf(vb, sizeof(vb), "%s", v->inject_verdict);
            }
            n = jl_pair(reply, (int)sizeof(reply), q_req, q_task, q_case,
                        pa, sha, 1, vb, sha, 1);
            if (n <= 0) {
                printf("FAIL %-40s pairing produced nothing\n", v->name);
                bad = 1;
                goto report;
            }
            snprintf(want, sizeof(want), "%s\n", v->reply);
            if (strcmp(reply, want) != 0) {
                printf("FAIL %-40s\n  got  %s  want %s", v->name, reply, want);
                bad = 1;
            }
        } else {
            char want[JUDGE_LINE_MAX];
            snprintf(want, sizeof(want), "%s\n", v->reply);
            if (got == 0) {
                printf("FAIL %-40s no reply, wanted %s", v->name, want);
                bad = 1;
            } else if (strcmp(reply, want) != 0) {
                printf("FAIL %-40s\n  got  %s  want %s", v->name, reply, want);
                bad = 1;
            }
        }
report:
        if (!bad) {
            printf("ok   %-40s %s", v->name,
                   v->reply ? v->reply : "(refused, no reply)");
            if (v->reply) printf("\n");
        } else {
            fails++;
        }
    }

    printf("%s (%d vectors, %d failed)\n",
           fails == 0 ? "all checks passed" : "FAILURES", JV_COUNT, fails);
    return fails == 0 ? 0 : 1;
}
