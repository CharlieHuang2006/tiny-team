/*
 * test_watch -- host-side self-check for the four rules.
 *
 * The point is to answer three questions before any firmware exists:
 *
 *   W0  Does a stationary stream (Lorenz) raise false alarms?  Every R1 that
 *       fires here is a real false positive, measured, not guessed.
 *   W1..W3  When something is injected, does the right rule fire, and how long
 *       does it take?
 *   W4  When the quantiser goes blind, does the watcher refuse to certify a
 *       baseline instead of pretending?
 *
 * Build & run:
 *   cc -O2 -std=gnu99 -Imain -o /tmp/test_watch \
 *      main/tri_quant.c main/watch.c main/ternary.c main/chaos.c \
 *      bench/tools/test_watch.c -lm
 *   /tmp/test_watch
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "chaos.h"
#include "ternary.h"
#include "tri_quant.h"
#include "watch.h"

#define TICK_US    1000LL      /* the synthetic stream runs at 1 kHz        */
#define BLOCK      1024L       /* shorter blocks: 1.024 s, so 8 blocks is 8 s */

static const char *rule_name(int r)
{
    switch (r) {
    case WATCH_R_FORBID: return "R1 forbidden";
    case WATCH_R_RATE:   return "R2 rate drop";
    case WATCH_R_NOVEL:  return "R3 novel";
    case WATCH_R_SILENT: return "R4 silent";
    default:             return "?";
    }
}

/* Drain and print everything, counting per rule. */
static void drain(watch_t *w, const char *tag, long out[5])
{
    watch_ev_t ev;

    while (watch_poll(w, &ev)) {
        if (ev.rule >= 0 && ev.rule <= 4) out[ev.rule]++;
        printf("  %-3s %-13s t=%7.2fs", tag, rule_name(ev.rule),
               (double)ev.t_us / 1e6);
        if (ev.rule == WATCH_R_FORBID) {
            printf("  ch=%d %d->%d  n=%lu  base_row=%.0f  repeats=%d",
                   ev.ch, ev.a, ev.b, ev.n, ev.ma, ev.repeats);
        } else if (ev.rule == WATCH_R_RATE) {
            printf("  rate=%.3f  floor=%.3f", ev.ma, ev.mb);
        } else if (ev.rule == WATCH_R_NOVEL) {
            printf("  novel=%.3f  limit=%.3f  n=%lu", ev.ma, ev.mb, ev.n);
        } else if (ev.rule == WATCH_R_SILENT) {
            printf("  silent=%.1fs", ev.ma);
        }
        printf("\n");
    }
}

static double entropy1(const uint32_t *h, int n)
{
    double tot = 0.0, hh = 0.0;

    for (int i = 0; i < n; i++) tot += (double)h[i];
    if (tot <= 0.0) return 0.0;
    for (int i = 0; i < n; i++) {
        if (h[i] == 0) continue;
        const double p = (double)h[i] / tot;
        hh -= p * (log(p) / log(2.0));
    }
    return hh;
}

/* Deterministic pseudo-random trits, for baselines that must be rich. */
static unsigned long long g_rng = 12345678901234567ULL;
static int rnd3(void)
{
    g_rng ^= g_rng >> 12;
    g_rng ^= g_rng << 25;
    g_rng ^= g_rng >> 27;
    return (int)((g_rng >> 33) % 3ULL);
}

/* W0: a stationary stream must not cry wolf. */
static void w0_lorenz(void)
{
    printf("W0 stationary Lorenz stream\n");

    static watch_t w;
    watch_init(&w, 1L << 20, BLOCK);

    lz_state_f_t s;
    lz_init_f(&s, 1.0f, 1.0f, 20.0f);

    long t[5] = { 0, 0, 0, 0, 0 };
    int64_t now = 0;
    long frozen_at = 0;

    for (long i = 0; i < 200000; i++) {
        for (int k = 0; k < 5; k++) lz_step_f(&s, 0.01f);
        now += TICK_US;

        watch_sample(&w, s.x, s.y, s.z, now);

        if (!w.base_frozen && w.syms == 60000) {
            const int rc = watch_baseline_freeze(&w);
            frozen_at = w.syms;
            printf("  baseline frozen at %ld syms (rc=%d) base_lz=%.3f sd=%.3f\n",
                   w.syms, rc, w.base_lz, w.base_lz_sd);
        }
    }

    printf("  syms=%ld blind=%ld lz=%.3f H1(27)=%.3f bits saturated=%d\n",
           watch_syms(&w), w.blind, watch_lz_rate(&w),
           entropy1(w.h1, WATCH_SYMS), w.lz.saturated);
    printf("  P2 cut x[%.3f %.3f] y[%.3f %.3f] z[%.3f %.3f]\n",
           triq_lo(&w.q[0]), triq_hi(&w.q[0]), triq_lo(&w.q[1]),
           triq_hi(&w.q[1]), triq_lo(&w.q[2]), triq_hi(&w.q[2]));
    printf("  %ld syms watched after the baseline, false alarms:\n",
           200000 - frozen_at);
    drain(&w, "W0", t);
    printf("  W0 totals: R1=%ld R2=%ld R3=%ld R4=%ld\n", t[1], t[2], t[3], t[4]);

    watch_free(&w);
}

/* W1.  The baseline is built so that channel 0 only ever visits 0 and 1: rows
 * 0 and 1 are well populated, but 0->2 has never happened.  Then it happens. */
static void w1_r1(void)
{
    printf("W1 inject a transition the baseline never had\n");

    static watch_t w;
    watch_init(&w, 1L << 20, BLOCK);

    int64_t now = 0;
    for (long i = 0; i < 40000; i++) {
        watch_symbol(&w, (int)(i % 2), (int)((i / 2) % 3), (int)((i / 6) % 3), now);
        now += TICK_US;
        if (i == 20000) watch_baseline_freeze(&w);
    }
    printf("  baseline row0: %lu %lu %lu   row1: %lu %lu %lu   (min_evidence=%d)\n",
           w.base_cnt3[0][0][0], w.base_cnt3[0][0][1], w.base_cnt3[0][0][2],
           w.base_cnt3[0][1][0], w.base_cnt3[0][1][1], w.base_cnt3[0][1][2],
           WATCH_MIN_EVID);

    watch_symbol(&w, 0, 1, 1, now); now += TICK_US;
    watch_symbol(&w, 2, 1, 1, now); now += TICK_US;    /* 0 -> 2, never seen */

    long t[5] = { 0, 0, 0, 0, 0 };
    int found = 0;
    watch_ev_t ev;
    while (watch_poll(&w, &ev)) {
        t[ev.rule]++;
        if (ev.rule == WATCH_R_FORBID && ev.ch == 0 && ev.a == 0 && ev.b == 2) {
            found = 1;
            printf("  R1 ch=0 0->2 at t=%.3fs  base_row=%.0f repeats=%d\n",
                   (double)ev.t_us / 1e6, ev.ma, ev.repeats);
        }
    }
    printf("  W1 result: R1 on 0->2 %s (events: R1=%ld R2=%ld R3=%ld)\n",
           found ? "fired -- ok" : "MISSING -- WRONG", t[1], t[2], t[3]);

    watch_free(&w);
}

/* W2.  A rich baseline, then a period-2 stream: the phrase rate collapses and
 * R2 must say so after HOLD, not on the first low block. */
static void w2_r2(void)
{
    printf("W2 inject repetition (something holding the channel)\n");

    static watch_t w;
    watch_init(&w, 1L << 20, BLOCK);

    int64_t now = 0;
    for (long i = 0; i < 40000; i++) {
        watch_symbol(&w, rnd3(), rnd3(), rnd3(), now);
        now += TICK_US;
        if (i == 30000) watch_baseline_freeze(&w);
    }
    printf("  baseline lz=%.3f mean=%.3f sd=%.3f blocks=%ld\n",
           watch_lz_rate(&w), w.base_lz, w.base_lz_sd, w.blocks_seen);
    const int64_t inject_at = now;

    long t[5] = { 0, 0, 0, 0, 0 };
    int64_t first_r2 = 0;
    for (long i = 0; i < 60000; i++) {
        watch_symbol(&w, (int)(i % 2), 0, 0, now);
        now += TICK_US;
        watch_idle(&w, now);

        watch_ev_t ev;
        while (watch_poll(&w, &ev)) {
            t[ev.rule]++;
            if (ev.rule == WATCH_R_RATE && first_r2 == 0) {
                first_r2 = ev.t_us;
                printf("  R2 at t=%.3fs  rate=%.3f floor=%.3f\n",
                       (double)ev.t_us / 1e6, ev.ma, ev.mb);
            }
        }
    }
    printf("  W2 result: R2 %s (delay %.1fs; totals R1=%ld R2=%ld R3=%ld)\n",
           first_r2 ? "fired -- ok" : "MISSING -- WRONG",
           first_r2 ? (double)(first_r2 - inject_at) / 1e6 : 0.0,
           t[1], t[2], t[3]);

    watch_free(&w);
}

static void w3_silence(void)
{
    printf("W3 inject silence\n");

    static watch_t w;
    watch_init(&w, 1L << 20, BLOCK);

    int64_t now = 0;
    for (long i = 0; i < 20000; i++) {
        watch_symbol(&w, rnd3(), rnd3(), rnd3(), now);
        now += TICK_US;
        if (i == 10000) watch_baseline_freeze(&w);
    }

    now += WATCH_SILENT_US + 1000000LL;          /* 31 s of nothing */
    watch_idle(&w, now);

    long t[5] = { 0, 0, 0, 0, 0 };
    drain(&w, "W3", t);
    printf("  W3 result: R4 fired %ld time(s) -- %s\n", t[4],
           t[4] == 1 ? "ok" : "WRONG");

    watch_free(&w);
}

static void w4_blind(void)
{
    printf("W4 blind quantiser must refuse to certify a baseline\n");

    static watch_t w;
    watch_init(&w, 8192, BLOCK);

    int64_t now = 0;
    for (long i = 0; i < 30000; i++) {           /* a constant is not a stream */
        watch_sample(&w, 1.0, 2.0, 3.0, now);
        now += TICK_US;
    }

    long t[5] = { 0, 0, 0, 0, 0 };
    const int rc = watch_baseline_freeze(&w);
    drain(&w, "W4", t);

    printf("  blind=%ld freeze_rc=%d events(R1+R2+R3)=%ld -- %s\n",
           w.blind, rc, t[1] + t[2] + t[3],
           (rc == -1 && t[1] + t[2] + t[3] == 0)
               ? "ok: refused to certify" : "WRONG");

    watch_free(&w);
}

int main(void)
{
    printf("== watch rule self-check ==\n");
    w0_lorenz();
    w1_r1();
    w2_r2();
    w3_silence();
    w4_blind();
    return 0;
}

