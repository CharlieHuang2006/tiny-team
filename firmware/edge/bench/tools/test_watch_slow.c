/*
 * test_watch_slow -- the rules at 10 Hz, and two sources on one board.
 *
 * M1 was measured on a 10^3 frames/s radio and on a 72 k symbols/s engine, with
 * one set of constants baked into the translation unit.  A phone is neither:
 * BLE advertising from one device lands at 1-10 Hz, three orders of magnitude
 * slower, and at that rate the M1 constants stop describing the stream and
 * start describing the block:
 *
 *   2048 symbols of block = 204 s, so R2 could never speak;
 *   30 s of silence is shorter than a phone lying on a table, so R4 would.
 *
 * So watch_cfg_t exists, and this file is what says it works.  Checked here:
 *
 *   S0  the preset, and that the defaults did not move
 *   S1  a stationary 10 Hz source raises nothing (false positives are the only
 *       metric that matters for an observer nobody is watching)
 *   S2  a transition the baseline never produced is reported at once
 *   S3  10 minutes of silence is reported, 9:59 is not
 *   S4  a stream that becomes periodic trips R2 inside its hold window
 *   S5  a source that cannot be split into three still refuses to certify
 *   S6  two instances on one board are independent: one source's anomaly does
 *       not move the other's verdict, and neither sees the other's baseline
 *
 * Build & run:
 *   cc -O2 -std=gnu99 -Imain -o /tmp/test_watch_slow \
 *      main/tri_quant.c main/watch.c main/ternary.c main/chaos.c \
 *      bench/tools/test_watch_slow.c -lm
 *   /tmp/test_watch_slow
 */
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "ternary.h"
#include "tri_quant.h"
#include "watch.h"

#define RATE_HZ     10.0
#define TICK_US     (1000000LL / 10)     /* one sample every 100 ms          */
#define WARM_SAMP   12000L               /* 20 min: enough to see all 27     */
#define RUN_SAMP    36000L               /* 60 min after the baseline        */

static int s_fail;

static void ok(int cond, const char *fmt, ...)
{
    va_list ap;
    char buf[512];

    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);

    printf("  %s %s\n", cond ? "ok  " : "FAIL", buf);
    if (!cond) s_fail++;
}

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

static void drain(watch_t *w, const char *tag, long out[5])
{
    watch_ev_t ev;

    while (watch_poll(w, &ev)) {
        if (ev.rule >= 0 && ev.rule <= 4) out[ev.rule]++;
        printf("  %-4s %-13s t=%8.2fs", tag, rule_name(ev.rule),
               (double)ev.t_us / 1e6);
        if (ev.rule == WATCH_R_FORBID) {
            printf("  ch=%d %d->%d  n=%lu  base_row=%.0f", ev.ch, ev.a, ev.b,
                   ev.n, ev.ma);
        } else if (ev.rule == WATCH_R_RATE) {
            printf("  rate=%.3f  floor=%.3f", ev.ma, ev.mb);
        } else if (ev.rule == WATCH_R_SILENT) {
            printf("  silent=%.1fs", ev.ma);
        }
        printf("\n");
    }
}

static double lcg(uint32_t *s)
{
    *s = *s * 1664525u + 1013904223u;
    return (double)(*s >> 8) / 16777216.0;
}

/* A stationary three-channel source with three different periodicities plus a
 * little noise, so no channel is constant and none of them is degenerate. */
static void stationary(uint32_t *s, double t, float *x, float *y, float *z)
{
    *x = (float)(sin(2.0 * M_PI * 0.13 * t) + 0.15 * (lcg(s) - 0.5));
    *y = (float)(sin(2.0 * M_PI * 0.07 * t + 1.1) + 0.15 * (lcg(s) - 0.5));
    *z = (float)(sin(2.0 * M_PI * 0.21 * t + 2.3) + 0.15 * (lcg(s) - 0.5));
}

static void feed_stationary(watch_t *w, uint32_t *seed, double *t, long n)
{
    for (long i = 0; i < n; i++) {
        float x, y, z;
        stationary(seed, *t, &x, &y, &z);
        watch_sample(w, x, y, z, (int64_t)(*t * 1e6));
        *t += 1.0 / RATE_HZ;
    }
}

static void cfg_report(const watch_cfg_t *c)
{
    printf("  cfg: nmax=%ld block=%ld novel_win=%ld min_evid=%lu "
           "cool=%.0fs hold=%.0fs silent=%.0fs\n",
           c->nmax, c->block_len, c->novel_win, c->min_evid,
           (double)c->cool_us / 1e6, (double)c->hold_us / 1e6,
           (double)c->silent_us / 1e6);
}

int main(void)
{
    static watch_t w, wa, wb;
    static watch_cfg_t cfg;
    long ev[5];
    uint32_t seed = 12345u;
    double t;

    printf("S0 the preset, and the promise that the defaults did not move\n");
    watch_cfg_radio_10hz(&cfg);
    cfg_report(&cfg);
    ok(cfg.block_len == 50, "block_len is 5 s at 10 Hz, not 204 s");
    ok(cfg.silent_us == 600LL * 1000000LL, "silence window is 10 min");
    watch_cfg_defaults(&cfg);
    ok(cfg.min_evid == WATCH_MIN_EVID && cfg.cool_us == WATCH_COOL_US &&
       cfg.hold_us == WATCH_HOLD_US && cfg.silent_us == WATCH_SILENT_US &&
       cfg.novel_win == WATCH_NOVEL_WIN,
       "watch_cfg_defaults() equals the four M1 macros exactly");

    /* ---------------------------------------------------------------- S1 */
    printf("\nS1 stationary 10 Hz source: 20 min warm-up, then 60 min watched\n");
    watch_cfg_radio_10hz(&cfg);
    watch_init_cfg(&w, &cfg);

    t = 0.0;
    feed_stationary(&w, &seed, &t, WARM_SAMP);
    ok(watch_baseline_freeze(&w) == 0,
       "baseline frozen after %ld samples (%.0f s)", watch_syms(&w),
       (double)watch_syms(&w) / RATE_HZ);

    memset(ev, 0, sizeof(ev));
    feed_stationary(&w, &seed, &t, RUN_SAMP);
    watch_idle(&w, (int64_t)(t * 1e6));
    drain(&w, "S1", ev);

    ok(ev[WATCH_R_FORBID] == 0 && ev[WATCH_R_RATE] == 0 &&
       ev[WATCH_R_NOVEL] == 0 && ev[WATCH_R_SILENT] == 0,
       "%ld symbols watched, none of the four rules fired "
       "(R1=%ld R2=%ld R3=%ld R4=%ld)",
       watch_syms(&w), ev[1], ev[2], ev[3], ev[4]);
    watch_free(&w);

    /* ---------------------------------------------------------------- S2 */
    printf("\nS2 a transition the baseline never produced\n");
    watch_cfg_radio_10hz(&cfg);
    watch_init_cfg(&w, &cfg);

    /* Cycling 0,1,2 means only three of the nine transitions per channel were
     * ever seen: 0->1, 1->2, 2->0.  A repeat (1->1) is therefore forbidden. */
    for (long i = 0; i < WARM_SAMP; i++) {
        const int v = (int)(i % 3);
        watch_symbol(&w, v, v, v, (int64_t)(i * TICK_US));
    }
    ok(watch_baseline_freeze(&w) == 0, "baseline frozen on a cycling stream");

    memset(ev, 0, sizeof(ev));
    const int64_t t0 = WARM_SAMP * TICK_US;
    watch_symbol(&w, 1, 1, 1, t0);              /* 2->1: never seen        */
    watch_symbol(&w, 1, 1, 1, t0 + TICK_US);    /* 1->1: never seen        */
    drain(&w, "S2", ev);
    ok(ev[WATCH_R_FORBID] >= 1, "R1 fired on the first impossible transition");

    /* ---------------------------------------------------------------- S3 */
    printf("\nS3 silence: 9:59 must not speak, 10:00 must\n");
    memset(ev, 0, sizeof(ev));
    watch_idle(&w, t0 + TICK_US + 599LL * 1000000LL);
    drain(&w, "S3a", ev);
    ok(ev[WATCH_R_SILENT] == 0, "no R4 at 599 s of silence");

    watch_idle(&w, t0 + TICK_US + 601LL * 1000000LL);
    drain(&w, "S3b", ev);
    ok(ev[WATCH_R_SILENT] == 1, "R4 at 601 s of silence");

    watch_idle(&w, t0 + TICK_US + 700LL * 1000000LL);
    drain(&w, "S3c", ev);
    ok(ev[WATCH_R_SILENT] == 1, "still one R4 per window, not one per poll");
    watch_free(&w);

    /* ---------------------------------------------------------------- S4 */
    printf("\nS4 the stream turns periodic: R2 inside its hold window\n");
    watch_cfg_radio_10hz(&cfg);
    watch_init_cfg(&w, &cfg);

    t = 0.0;
    feed_stationary(&w, &seed, &t, WARM_SAMP);
    ok(watch_baseline_freeze(&w) == 0, "baseline frozen");

    memset(ev, 0, sizeof(ev));
    const int64_t t_per = (int64_t)(t * 1e6);
    /* A four-symbol cycle: after a few blocks the dictionary stops growing, so
     * the phrase rate per block falls to near zero -- the beacon signature. */
    for (long i = 0; i < 3600; i++) {                    /* 6 min */
        const int s = (int)(i % 4);
        watch_symbol(&w, s / 2, s % 2, (s + 1) % 2, t_per + i * TICK_US);
    }
    watch_idle(&w, t_per + 3600 * TICK_US);
    drain(&w, "S4", ev);
    ok(ev[WATCH_R_RATE] >= 1, "R2 fired %ld time(s) in %.0f s",
       ev[WATCH_R_RATE], 3600.0 / RATE_HZ);
    watch_free(&w);

    /* ---------------------------------------------------------------- S5 */
    printf("\nS5 a source with no third value must not certify a baseline\n");
    watch_cfg_radio_10hz(&cfg);
    watch_init_cfg(&w, &cfg);
    for (long i = 0; i < 1000; i++) {
        watch_sample(&w, -60.0f, 7.0f, 1.0f, (int64_t)(i * TICK_US));
    }
    ok(watch_baseline_freeze(&w) == -1,
       "freeze refused (constant RSSI: nothing to split into three)");
    watch_free(&w);

    /* ---------------------------------------------------------------- S6 */
    printf("\nS6 two sources, one board: A stationary, B injected\n");
    watch_cfg_radio_10hz(&cfg);
    watch_init_cfg(&wa, &cfg);
    watch_init_cfg(&wb, &cfg);

    t = 0.0;
    feed_stationary(&wa, &seed, &t, WARM_SAMP);
    for (long i = 0; i < WARM_SAMP; i++) {
        const int v = (int)(i % 3);
        watch_symbol(&wb, v, v, v, (int64_t)(i * TICK_US));
    }
    ok(watch_baseline_freeze(&wa) == 0 && watch_baseline_freeze(&wb) == 0,
       "both baselines frozen, independently");

    watch_symbol(&wb, 1, 1, 1, (int64_t)(t * 1e6));
    watch_symbol(&wb, 1, 1, 1, (int64_t)(t * 1e6) + TICK_US);
    feed_stationary(&wa, &seed, &t, 600);                /* 1 min, same clock */

    long eva[5] = {0}, evb[5] = {0};
    drain(&wa, "S6a", eva);
    drain(&wb, "S6b", evb);
    ok(evb[WATCH_R_FORBID] >= 1, "lane B (the injected source) raised R1");
    ok(eva[WATCH_R_FORBID] == 0 && eva[WATCH_R_RATE] == 0 &&
       eva[WATCH_R_NOVEL] == 0, "lane A (the stationary source) stayed silent");
    ok(watch_syms(&wa) != watch_syms(&wb),
       "each lane counts its own symbols (%ld vs %ld)",
       watch_syms(&wa), watch_syms(&wb));
    watch_free(&wa);
    watch_free(&wb);

    printf("\n%d failed\n", s_fail);
    return s_fail ? 1 : 0;
}
