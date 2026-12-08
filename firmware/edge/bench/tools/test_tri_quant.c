/*
 * test_tri_quant -- host-side self-check for the sample-rate ternary
 * quantiser.  Runs on the Mac, no board involved.
 *
 * What it establishes, in order of importance:
 *
 *   T5  Agreement between two independent observers of the same Lorenz stream:
 *       the P2 quantiser (which knows nothing) against the fixed cut the
 *       board's closed loop actually converged to in run 2 phase 3
 *       (/tmp/ub9.log, t=339585 ms).  This is the M1 headline number, and it is
 *       measurable before any firmware change.
 *
 *   T2  Same, against the exact empirical quantiles of the stream -- so a low
 *       T5 cannot be blamed on P2 when it is really the board cut that sits
 *       off-centre.
 *
 *   T1  Uniform input: the two thresholds must land on 1/3 and 2/3.
 *   T3  Tied input (RSSI-like integers): the quantiser must declare itself
 *       degenerate rather than invent trits.
 *   T6  Forgetting: after the distribution moves, the markers must move.
 *   T4  Throughput, so the on-board budget is not a guess.
 *
 * Build & run:
 *   cc -O2 -std=gnu99 -Imain -o /tmp/test_tri_quant \
 *      main/tri_quant.c main/chaos.c bench/tools/test_tri_quant.c -lm
 *   /tmp/test_tri_quant
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "tri_quant.h"
#include "chaos.h"

#define NSYM    200000      /* symbols per channel                       */
#define STRIDE  5           /* integration steps per symbol, as the board */
#define WARMUP  20000       /* symbols excluded from the agreement score  */

/* The cut the closed loop converged to: /tmp/ub9.log, "cut x[..] y[..] z[..]"
 * printed at t=339585 ms, the last heartbeat of run 2 phase 3.  The cell the
 * run remembered as sharpest had z[18.67 27.63]; this is the live value at the
 * end of the phase. */
#define BC_XLO (-3.64)
#define BC_XHI ( 3.37)
#define BC_YLO (-3.15)
#define BC_YHI ( 2.84)
#define BC_ZLO (18.69)
#define BC_ZHI ( 27.61)

static double now_s(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + 1e-9 * (double)ts.tv_nsec;
}

static int cmp_d(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

/* xorshift64*, so every run on every machine sees the same stream */
static unsigned long long g_rng = 88172645463325252ULL;
static double uni(void)
{
    g_rng ^= g_rng >> 12;
    g_rng ^= g_rng << 25;
    g_rng ^= g_rng >> 27;
    return (double)((g_rng * 2685821657736338717ULL) >> 11) / 9007199254740992.0;
}

static int board_trit(double v, double lo, double hi)
{
    if (v < lo) return 0;
    if (v <= hi) return 1;
    return 2;
}

static void t1_uniform(void)
{
    triq_t q;
    triq_init_n(&q, 1L << 20);
    long bin[3] = { 0, 0, 0 };
    for (long i = 0; i < NSYM; i++) bin[triq_push(&q, uni())]++;

    printf("T1 uniform    lo=%.5f (want 0.33333)  hi=%.5f (want 0.66667)  "
           "bins %.2f/%.2f/%.2f %%  degenerate=%d\n",
           triq_lo(&q), triq_hi(&q),
           100.0 * bin[0] / NSYM, 100.0 * bin[1] / NSYM, 100.0 * bin[2] / NSYM,
           q.degenerate);
}

/* Lorenz, float kernel, sampled every STRIDE steps -- the board's own clock. */
static void lorenz(double *X, double *Y, double *Z, int n)
{
    lz_state_f_t s;
    lz_init_f(&s, 1.0f, 1.0f, 20.0f);
    for (int i = 0; i < n; i++) {
        for (int k = 0; k < STRIDE; k++) lz_step_f(&s, 0.01f);
        X[i] = s.x;
        Y[i] = s.y;
        Z[i] = s.z;
    }
}

static void report_channel(const char *name, const double *v,
                           double blo, double bhi)
{
    /* ground truth quantiles of this very stream */
    double *copy = malloc(sizeof(double) * NSYM);
    memcpy(copy, v, sizeof(double) * NSYM);
    qsort(copy, NSYM, sizeof(double), cmp_d);
    double t_lo = copy[NSYM / 3];
    double t_hi = copy[(2 * NSYM) / 3];
    free(copy);

    triq_t q;
    triq_init_n(&q, 1L << 20);
    long agree_p2 = 0, agree_emp = 0, n = 0;
    for (int i = 0; i < NSYM; i++) {
        int tr = triq_push(&q, v[i]);
        if (i < WARMUP) continue;
        n++;
        if (tr == board_trit(v[i], blo, bhi)) agree_p2++;
        if (tr == board_trit(v[i], t_lo, t_hi)) agree_emp++;
    }

    printf("T2 lorenz %s  P2 in [%.3f %.3f]  stream [%.3f %.3f]  "
           "board [%.2f %.2f]\n", name, triq_lo(&q), triq_hi(&q),
           t_lo, t_hi, blo, bhi);
    printf("T5 agree  %s  P2-vs-board %.2f%%   P2-vs-exact %.2f%%   (n=%ld)\n",
           name, 100.0 * agree_p2 / n, 100.0 * agree_emp / n, n);
}

/* T8: what decimating the ADAPTATION costs the trit stream.
 *
 * The reference is the exact estimator (adapt = 1, the object T5 scores).  Each
 * candidate recomputes the markers every D samples and classifies the other
 * samples against the thresholds it holds.  Three things must survive, and each
 * has a line here: the bins stay near a third each, the trits stay identical to
 * the exact estimator's, and the agreement with the board cut does not move --
 * R1 counts transitions between emitted trits, so it only cares that the stream
 * is the same stream. */
static void t8_adapt(const char *name, const double *v, double blo, double bhi)
{
    static const uint16_t D[] = { 4, 8, 16, 64 };

    unsigned char *ref = malloc(NSYM);
    if (!ref) { fprintf(stderr, "oom\n"); return; }

    triq_t q;
    triq_init_n(&q, 1L << 20);
    long rb[3] = { 0, 0, 0 }, ragree = 0, n = 0;
    for (int i = 0; i < NSYM; i++) {
        int tr = triq_push(&q, v[i]);
        ref[i] = (unsigned char)tr;
        rb[tr]++;
        if (i < WARMUP) continue;
        n++;
        if (tr == board_trit(v[i], blo, bhi)) ragree++;
    }
    double lo1 = triq_lo(&q), hi1 = triq_hi(&q);

    printf("T8 adapt %s  exact    bins %.1f/%.1f/%.1f %%  vs-board %.2f %%  "
           "thr [%.4f %.4f]\n", name, 100.0 * rb[0] / NSYM,
           100.0 * rb[1] / NSYM, 100.0 * rb[2] / NSYM, 100.0 * ragree / n,
           lo1, hi1);

    for (unsigned k = 0; k < sizeof D / sizeof D[0]; k++) {
        triq_t qa;
        triq_init_n(&qa, 1L << 20);
        triq_set_adapt(&qa, D[k]);
        long ab[3] = { 0, 0, 0 }, same = 0, agree = 0;
        for (int i = 0; i < NSYM; i++) {
            int tr = triq_push(&qa, v[i]);
            ab[tr]++;
            if (i < WARMUP) continue;
            if (tr == ref[i]) same++;
            if (tr == board_trit(v[i], blo, bhi)) agree++;
        }
        printf("T8 adapt %s  D=%-3u   bins %.1f/%.1f/%.1f %%  vs-board %.2f %%  "
               "same %.3f %%  dthr %+.4f/%+.4f\n", name, D[k],
               100.0 * ab[0] / NSYM, 100.0 * ab[1] / NSYM, 100.0 * ab[2] / NSYM,
               100.0 * agree / n, 100.0 * same / n,
               triq_lo(&qa) - lo1, triq_hi(&qa) - hi1);
    }

    free(ref);
}

static void t3_ties(void)
{
    /* RSSI-like streams: a single value carrying a big block of the mass.
     *
     * Whether that makes the stream unsplittable depends on WHERE the block
     * sits, not on how big it is.  If the block covers the whole middle third
     * the two thresholds collapse onto it and no partition exists; if the block
     * sits at one end, the stream still splits and the quantiser must go on
     * working.  Both cases are checked, because a degenerate-flag that fires on
     * everything is as useless as one that never fires. */

    triq_t a;                      /* atom at the bottom */
    triq_init_n(&a, 8192);
    long ba[3] = { 0, 0, 0 };
    for (long i = 0; i < NSYM; i++) {
        double r = uni();
        double v = (r < 0.40) ? -95.0 : (-90.0 + uni() * 55.0);
        ba[triq_push(&a, v)]++;
    }
    printf("T3a edge atom  degenerate=%d (want 0)  lo=%.6f hi=%.6f gap=%.3e "
           "span=%.1f  bins %.1f/%.1f/%.1f %%  %s\n",
           a.degenerate, triq_lo(&a), triq_hi(&a),
           triq_hi(&a) - triq_lo(&a), a.q[4] - a.q[0],
           100.0 * ba[0] / NSYM, 100.0 * ba[1] / NSYM, 100.0 * ba[2] / NSYM,
           a.degenerate ? "WRONG: refused a stream that splits" : "ok");

    triq_t b;                      /* atom across the middle third */
    triq_init_n(&b, 8192);
    long bb[3] = { 0, 0, 0 };
    for (long i = 0; i < NSYM; i++) {
        double r = uni();
        double v;
        if (r < 0.30)      v = -95.0 + uni() * 5.0;
        else if (r < 0.70) v = -60.0;
        else               v = -55.0 + uni() * 5.0;
        bb[triq_push(&b, v)]++;
    }
    printf("T3b mid atom   degenerate=%d (want 1)  lo=%.6f hi=%.6f gap=%.3e "
           "span=%.1f  bins %.1f/%.1f/%.1f %%  %s\n",
           b.degenerate, triq_lo(&b), triq_hi(&b),
           triq_hi(&b) - triq_lo(&b), b.q[4] - b.q[0],
           100.0 * bb[0] / NSYM, 100.0 * bb[1] / NSYM, 100.0 * bb[2] / NSYM,
           b.degenerate ? "ok: declared blind" : "WRONG: STILL CLAIMING VISION");
}

static void t6_forget(void)
{
    triq_t q;
    triq_init_n(&q, 4096);
    for (long i = 0; i < 100000; i++) triq_push(&q, uni());       /* [0,1)   */
    printf("T6 drift      before: [%.3f %.3f]  ", triq_lo(&q), triq_hi(&q));
    for (long i = 0; i < 40000; i++) triq_push(&q, 10.0 + uni()); /* [10,11) */
    printf("after: [%.3f %.3f]  (want about [10.33 10.67])\n",
           triq_lo(&q), triq_hi(&q));
}

static void t4_speed(void)
{
    triq_t q;
    triq_init_n(&q, 1L << 20);
    const long n = 5000000;
    double t0 = now_s();
    for (long i = 0; i < n; i++) triq_push(&q, uni());
    double dt = now_s() - t0;
    printf("T4 speed      %.1f M samples/s per channel (host)\n", n / dt / 1e6);
}

int main(void)
{
    double *X = malloc(sizeof(double) * NSYM);
    double *Y = malloc(sizeof(double) * NSYM);
    double *Z = malloc(sizeof(double) * NSYM);
    if (!X || !Y || !Z) { fprintf(stderr, "oom\n"); return 2; }

    printf("== tri_quant self-check, %d symbols/channel, stride %d ==\n",
           NSYM, STRIDE);
    t1_uniform();
    lorenz(X, Y, Z, NSYM);
    report_channel("x", X, BC_XLO, BC_XHI);
    report_channel("y", Y, BC_YLO, BC_YHI);
    report_channel("z", Z, BC_ZLO, BC_ZHI);
    t8_adapt("x", X, BC_XLO, BC_XHI);
    t8_adapt("y", Y, BC_YLO, BC_YHI);
    t8_adapt("z", Z, BC_ZLO, BC_ZHI);
    t3_ties();
    t6_forget();
    t4_speed();

    /* NaN must be refused, not absorbed into q[0]/q[4] forever */
    triq_t q;
    triq_init_n(&q, 4096);
    for (int i = 0; i < 100; i++) triq_push(&q, uni());
    triq_push(&q, 0.0 / 0.0);
    printf("T7 nan        bad=%u  lo=%.4f (finite, unpoisoned)\n",
           q.bad, triq_lo(&q));

    free(X); free(Y); free(Z);
    return 0;
}

