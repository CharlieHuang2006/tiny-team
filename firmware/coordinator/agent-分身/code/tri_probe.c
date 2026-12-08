/*
 * tri_probe -- read-only measurement harness for the ternary Lorenz core.
 *
 * Nothing here is re-implemented: the program links the project's own
 * core/chaos.c, core/ternary.c and core/tri_quant.c and drives them the way
 * the firmware does (cosmos.c:315-316 -- lz_step_f(&lz, 0.005f) then
 * tri_classify(lz.x, 1.0) once per step).
 *
 * build, from this directory:
 *   cc -O2 -std=c11 -I ../../firmware/main/core tri_probe.c \
 *      ../../firmware/main/core/chaos.c \
 *      ../../firmware/main/core/ternary.c \
 *      ../../firmware/main/core/tri_quant.c -lm -o tri_probe
 * run:
 *   ./tri_probe > ../results-raw.txt
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "chaos.h"
#include "ternary.h"
#include "tri_quant.h"

#define DT        0.005f
#define BURN_IN   4000          /* 20 time units: onto the attractor     */
#define NSAMP     200000        /* 1000 time units of float RK4          */
#define DELTA     1.0

static float  xf[NSAMP];
static double xs[NSAMP];
static triseq_t seq;           /* 1 MiB, so: file scope                 */
static triseq_t *seq_used = &seq;   /* which slice the encoder is shown   */

static const char *NM[3] = { "L", "C", "R" };

static void hdr(const char *s) { printf("\n=== %s ===\n", s); }
static void dump_stream(const char *path, const unsigned char *s, long n);

/* ------------------------------------------------------------------ */
/* the flow, exactly as the firmware integrates it                     */
/* ------------------------------------------------------------------ */
static void run_trajectory(void)
{
    lz_state_f_t s;
    long cross = 0, nonfinite = 0, z_band = 0;
    double mn = 1e30, mx = -1e30, zmin = 1e30, zmax = -1e30, ymin = 1e30, ymax = -1e30;
    xing_t lo, hi;

    lz_init_f(&s, 1.0f, 1.0f, 1.0f);
    xing_init(&lo, -DELTA);
    xing_init(&hi, +DELTA);

    for (int i = 0; i < BURN_IN; i++) lz_step_f(&s, DT);

    for (int i = 0; i < NSAMP; i++) {
        double f;
        lz_step_f(&s, DT);
        xf[i] = s.x;
        xs[i] = (double)s.x;
        if (!isfinite(s.x) || !isfinite(s.y) || !isfinite(s.z)) nonfinite++;
        if (xs[i] < mn) mn = xs[i];
        if (xs[i] > mx) mx = xs[i];
        if (s.z < zmin) zmin = s.z;
        if (s.z > zmax) zmax = s.z;
        if (s.y < ymin) ymin = s.y;
        if (s.y > ymax) ymax = s.y;
        if (fabs((double)s.z) <= DELTA) z_band++;
        if (xing_feed(&lo, xs[i], &f)) cross++;
        if (xing_feed(&hi, xs[i], &f)) cross++;
    }

    hdr("0. flow: core/chaos.c lz_step_f, float RK4, sigma=10 rho=28 beta=8/3");
    printf("dt                        = %.4f  (%.0f samples per time unit)\n",
           (double)DT, 1.0 / (double)DT);
    printf("samples                   = %d after %d burn-in steps (%.0f time units)\n",
           NSAMP, BURN_IN, NSAMP * (double)DT);
    printf("x range                   = [%+.4f, %+.4f]\n", mn, mx);
    printf("y range                   = [%+.4f, %+.4f]\n", ymin, ymax);
    printf("z range                   = [%+.4f, %+.4f]   |z|<=delta: %ld samples (%.4f%%)\n",
           zmin, zmax, z_band, 100.0 * (double)z_band / NSAMP);
    printf("non-finite states         = %ld (float is adequate here)\n", nonfinite);
    printf("crossings of x=+-delta    = %ld  -> %.3f per time unit, %.5f per sample\n",
           cross, (double)cross / (NSAMP * (double)DT), (double)cross / (double)NSAMP);
}

/* ------------------------------------------------------------------ */
/* the ternary slice                                                   */
/* ------------------------------------------------------------------ */
static void slice(double delta)
{
    tri_clear(&seq);
    for (int i = 0; i < NSAMP; i++) tri_push(&seq, tri_classify(xs[i], delta));
}

static void report_slice(double delta, int verbose)
{
    unsigned long cnt[3][3], occ[3] = { 0, 0, 0 };
    long n = seq.n;
    long phrases = 0;

    printf("\n--- delta = %.3f  (%ld symbols) ---\n", delta, n);
    for (long i = 0; i < n; i++) occ[seq.s[i]]++;
    printf("occupancy   L=%.4f  C=%.4f  R=%.4f   (counts %lu / %lu / %lu)\n",
           (double)occ[0] / n, (double)occ[1] / n, (double)occ[2] / n,
           occ[0], occ[1], occ[2]);

    tri_transitions(&seq, cnt);
    printf("transition counts, row = from, bracket = P(to|from):\n");
    printf("      ->L               ->C               ->R          row total\n");
    for (int i = 0; i < 3; i++) {
        unsigned long row = cnt[i][0] + cnt[i][1] + cnt[i][2];
        printf(" %s ", NM[i]);
        for (int j = 0; j < 3; j++)
            printf("%8lu(%7.5f) ", cnt[i][j], row ? (double)cnt[i][j] / row : 0.0);
        printf("%9lu\n", row);
    }

    printf("forbidden (tri_forbidden, min_evidence=30): ");
    {
        int any = 0;
        for (int i = 0; i < 3; i++)
            for (int j = 0; j < 3; j++)
                if (tri_forbidden(cnt, i, j, 30)) { printf("%s->%s ", NM[i], NM[j]); any = 1; }
        printf("%s\n", any ? "" : "none");
    }

    printf("H1 = %.6f   H2 = %.6f bits/symbol\n",
           tri_entropy_1(&seq), tri_entropy_2(&seq));

    if (!verbose) {
        printf("LZ78 (n=%ld) = %.6f bits/symbol\n", n,
               tri_lz_rate(&seq, n, &phrases));
        return;
    }

    printf("H_n (joint) and H_n - H_n-1 (the entropy-rate estimate):\n");
    printf("  N        H_n        H_n-H_n-1     windows\n");
    {
        double prev = 0.0;
        for (int N = 1; N <= 12; N++) {
            long ns = 0;
            double h = tri_entropy_n(&seq, seq.n, N, &ns);
            printf(" %2d  %11.6f  %11.6f  %9ld\n", N, h, N == 1 ? h : h - prev, ns);
            prev = h;
        }
    }

    printf("LZ78, the only estimator that can span the long runs:\n");
    printf("        n      phrases    rate (bits/symbol)\n");
    {
        long nn[5] = { 10000, 25000, 50000, 100000, 200000 };
        for (int k = 0; k < 5; k++) {
            long ph = 0;
            double r;
            if (nn[k] > seq.n) continue;
            r = tri_lz_rate(&seq, (int)nn[k], &ph);
            printf("  %7ld  %9ld  %18.6f\n", nn[k], ph, r);
        }
    }
}

/* ------------------------------------------------------------------ */
/* dwell statistics: what the 3x3 matrix cannot see                    */
/* ------------------------------------------------------------------ */
static void dwell(void)
{
    long runs[3] = { 0 }, len[3] = { 0 };
    long maxlen[3] = { 0 };
    int i = 0;

    while (i < seq.n) {
        int s = seq.s[i], k = 1;
        i++;
        while (i < seq.n && seq.s[i] == s) { k++; i++; }
        runs[s]++; len[s] += k;
        if (k > maxlen[s]) maxlen[s] = k;
    }

    hdr("3. dwell statistics (one symbol per 5 ms step)");
    for (int s = 0; s < 3; s++)
        printf("%s: runs=%6ld  mean=%8.2f sym (%6.2f t.u.)  max=%5ld sym\n",
               NM[s], runs[s], runs[s] ? (double)len[s] / runs[s] : 0.0,
               runs[s] ? (double)len[s] / runs[s] * (double)DT : 0.0, maxlen[s]);
    printf("sum of L+R runs = %ld lobe visits over %.0f time units -> %.4f visits per t.u.\n",
           runs[0] + runs[2], NSAMP * (double)DT,
           (double)(runs[0] + runs[2]) / (NSAMP * (double)DT));
}

/* A "visit" is a maximal stretch in one lobe with the C symbols dropped.
 * This is the natural two-symbol encoding of the attractor; comparing its
 * information content per time unit against lambda_max/ln2 says how much of
 * the flow's entropy the L/C/R slice actually carries. */
static void visits(void)
{
    static int  side[NSAMP / 2];
    static long dur[NSAMP / 2];
    long nv = 0;
    long t2[2][2] = { { 0 } };
    long bin[64] = { 0 };          /* 64 bins of 10 samples = 0.05 t.u. */
    double hside = 0.0, hdur = 0.0;
    long nb = 0;

    for (int i = 0; i < seq.n; ) {
        int s = seq.s[i];
        long k = 1;
        i++;
        while (i < seq.n && seq.s[i] == s) { k++; i++; }
        if (s == 1) continue;                       /* C: passage, not a visit */
        side[nv] = (s == 2); dur[nv] = k; nv++;
    }

    for (long v = 1; v < nv; v++) t2[side[v - 1]][side[v]]++;
    for (long v = 0; v < nv; v++) {
        long b = dur[v] / 10; if (b > 63) b = 63;
        bin[b]++;
    }
    for (int a = 0; a < 2; a++) {
        long row = t2[a][0] + t2[a][1];
        for (int b = 0; b < 2; b++) if (t2[a][b]) {
            double p = (double)t2[a][b] / row;
            hside -= (double)row / (double)(nv - 1) * p * log2(p);
        }
    }
    for (int b = 0; b < 64; b++) if (bin[b]) {
        double p = (double)bin[b] / (double)nv;
        hdur -= p * log2(p); nb++;
        (void)hside;
    }

    printf("\nvisits (C collapsed): %ld over %.0f time units (%.4f per t.u.)\n",
           nv, NSAMP * (double)DT, (double)nv / (NSAMP * (double)DT));
    printf("P(next visit is the other lobe) = %.4f / %.4f\n",
           (double)t2[0][1] / (t2[0][0] + t2[0][1]),
           (double)t2[1][0] / (t2[1][0] + t2[1][1]));
    printf("H(next lobe | current lobe) = %.4f bits per visit"
           "  -> %.4f bits per t.u.\n", hside,
           hside * (double)nv / (NSAMP * (double)DT));
    printf("H(visit length, 10-sample bins, %ld occupied, last bin overflows)"
           " = %.4f bits per visit  [indicative only]\n", nb, hdur);

    /* dwell distribution, the part a discrete itinerary cannot describe */
    {
        double sum = 0.0, sum2 = 0.0, mn = 1e30, mx = 0.0;
        for (long v = 0; v < nv; v++) {
            double d = (double)dur[v] * (double)DT;
            sum += d;
            sum2 += d * d;
            if (d < mn) mn = d;
            if (d > mx) mx = d;
        }
        {
            double m = sum / (double)nv;
            double var = sum2 / (double)nv - m * m;
            printf("dwell: mean = %.3f t.u.  sd = %.3f  min = %.3f  max = %.3f\n",
                   m, var > 0.0 ? sqrt(var) : 0.0, mn, mx);
        }
    }
    printf("note: lambda_max/ln2 = 1.3068 bits/t.u. is the flow's own ceiling;\n"
           "      the ladder above leaves the dwell times undescribed, and a\n"
           "      discrete itinerary alone cannot reach that ceiling.\n");

    /* The best model the core can express: itinerary + binned dwell as if the
     * two were independent.  It is still an upper bound on the true entropy
     * rate, but a far tighter one than an n-gram or LZ78 over raw symbols. */
    {
        double rate = (double)nv * (hside + hdur) / (double)NSAMP;
        printf("semi-Markov model rate = visits * (H_itinerary + H_dwell) / N\n"
               "                       = %ld * (%.4f + %.4f) / %d"
               " = %.5f bits/symbol = %.3f bits/t.u.\n",
               nv, hside, hdur, NSAMP, rate, rate / (double)DT);
        printf("ceiling from the flow = %.5f bits/symbol = 1.307 bits/t.u.;\n"
               "the model sits %.1fx above it, which is the price of pretending\n"
               "that itinerary and dwell are independent.\n",
               1.3068 * (double)DT, rate / (1.3068 * (double)DT));
    }
}

/* ------------------------------------------------------------------ */
/* balanced ternary                                                   */
/* ------------------------------------------------------------------ */
/* balanced base 3 decoder: residue 2 means digit -1 with a carry of +1 */
static void decode_balanced(long long v, int len, unsigned char *out)
{
    long long r = v;
    for (int i = len - 1; i >= 0; i--) {
        long long q = r / 3;
        int d = (int)(r - 3 * q);
        if (r < 0 && d != 0) { q -= 1; d = (int)(r - 3 * q); }  /* floor */
        if (d == 2) { d = -1; q += 1; }
        out[i] = (unsigned char)(d + 1);
        r = q;
    }
}

static void balanced(void)
{
    long long v;
    static unsigned char dec[40];

    hdr("4. balanced ternary encoding (L=-1, C=0, R=+1, most significant first)");
    printf("the run starts deep inside a lobe, so the first 30 symbols are all R.\n"
           "the encoding is therefore demonstrated from the richest 33-symbol\n"
           "window in the stream, where the word changes side three times.\n");
    {
        static triseq_t tail;
        long base = 0;

        /* pick the 33-symbol window that contains the most letters, so the
         * printed word shows the encoding actually changing side */
        {
            int best = -1;
            for (long o = 0; o + 33 <= seq.n; o++) {
                int seen[3] = { 0, 0, 0 }, d = 0;
                for (int k = 0; k < 33; k++) seen[seq.s[o + k]] = 1;
                for (int k = 0; k < 3; k++) d += seen[k];
                if (d > best) { best = d; base = o; }
                if (best == 3) break;
            }
        }
        tail.n = 0;
        for (long i = base; i < seq.n && tail.n < TRI_MAX; i++) {
            tail.s[tail.n++] = seq.s[i];
        }
        printf("offset %ld (richest 33-symbol window), next 60 symbols: ", base);
        for (long i = 0; i < 60 && i < tail.n; i++) printf("%s", NM[tail.s[i]]);
        printf("\n");
        seq_used = &tail;
    }

    printf("\n  len   tri_to_balanced()          digits (L=-1,C=0,R=+1)\n");
    for (int L = 3; L <= 33; L += 3) {
        v = tri_to_balanced(seq_used, L);
        printf("  %3d   %22lld   ", L, v);
        for (int i = 0; i < L; i++) printf("%d", (int)seq_used->s[i] - 1);
        printf("\n");
    }

    /* decode the word back.  The map from 3^L words onto the integers in
     * [-(3^L-1)/2, +(3^L-1)/2] has to be a bijection, else the encoding is a
     * hash and cannot be inverted.  Balanced base 3: residue 2 means digit
     * -1 and a carry of +1 into the next position -- getting that wrong is
     * the classic way to break the round trip. */
    v = tri_to_balanced(seq_used, 33);
    printf("\ndecode of that 33-digit integer back to symbols:\n  ");
    decode_balanced(v, 33, dec);
    for (int i = 0; i < 33; i++) printf("%c", NM[dec[i]][0]);
    printf("\n  original  : ");
    for (int i = 0; i < 33; i++) printf("%c", NM[seq_used->s[i]][0]);
    printf("\n");

    /* round trip on many random windows, which is what "bijection" means */
    {
        long bad = 0, tested = 0;
        unsigned long rng = 12345UL;
        for (int trial = 0; trial < 1000; trial++) {
            long off;
            triseq_t *w = (triseq_t *)malloc(sizeof(triseq_t));
            if (!w) break;
            rng = rng * 1103515245UL + 12345UL;
            off = (long)((rng >> 8) % (unsigned long)(seq.n - 40));
            w->n = 0;
            for (int i = 0; i < 40; i++) w->s[w->n++] = seq.s[off + i];
            for (int len = 5; len <= 39; len++) {
                long long val = tri_to_balanced(w, len);
                decode_balanced(val, len, dec);
                tested++;
                for (int i = 0; i < len; i++) {
                    if (dec[i] != w->s[i]) { bad++; break; }
                }
            }
            free(w);
        }
        printf("round trip over %ld random windows (len 5..39): %ld mismatches\n",
               tested, bad);
    }
}

/* ------------------------------------------------------------------ */
/* faithfulness: how much of the state does an N-symbol window pin?     */
/* ------------------------------------------------------------------ */
static void faithfulness(void)
{
    double var_all = 0.0, m = 0.0;
    for (int i = 0; i < NSAMP; i++) m += xs[i];
    m /= NSAMP;
    for (int i = 0; i < NSAMP; i++) var_all += (xs[i] - m) * (xs[i] - m);
    var_all /= (NSAMP - 1);

    hdr("5. locating power (tri_locate_sigma on x, delta=1)");
    printf("unconditional sd of x = %.4f, var = %.4f\n\n", sqrt(var_all), var_all);
    printf("  N   within-group sd   sd/sd_all   bits about x   bits/symbol\n");
    {
        double prev_bits = 0.0;
        for (int N = 1; N <= 10; N++) {
            long ns = 0;
            double sd = tri_locate_sigma(&seq, xs, seq.n, N, &ns);
            double bits = 0.5 * log2(var_all / (sd * sd));
            printf(" %2d  %15.6f   %8.5f   %12.5f   %11.6f\n",
                   N, sd, sd / sqrt(var_all), bits,
                   N == 1 ? bits : bits - prev_bits);
            prev_bits = bits;
        }
    }
}

/* ------------------------------------------------------------------ */
/* the quantiser the firmware runs on the microphone, same stream      */
/* ------------------------------------------------------------------ */
static void quantiser(void)
{
    triq_t q;
    long cnt[3] = { 0 }, blind = 0, ph = 0;
    double lz;

    hdr("6. tri_quant (P2) adaptive slice on the same x samples");
    triq_init_n(&q, 8192);
    for (int i = 0; i < NSAMP; i++) {
        uint8_t t = triq_push(&q, xf[i]);
        cnt[t]++;
        if (q.degenerate) blind++;
    }
    printf("thresholds   lo = %+8.4f   hi = %+8.4f   (fixed slice: -1 / +1)\n",
           (double)triq_lo(&q), (double)triq_hi(&q));
    printf("occupancy    L=%.4f C=%.4f R=%.4f\n",
           (double)cnt[0] / NSAMP, (double)cnt[1] / NSAMP, (double)cnt[2] / NSAMP);
    printf("degenerate   %ld samples (0 = the quantiser never went blind)\n", blind);

    tri_clear(&seq);
    triq_init_n(&q, 8192);
    for (int i = 0; i < NSAMP; i++) tri_push(&seq, (int)triq_push(&q, xf[i]));
    lz = tri_lz_rate(&seq, 50000, &ph);
    printf("H1 = %.6f  H2 = %.6f  LZ78(n=50000) = %.6f bits/symbol\n",
           tri_entropy_1(&seq), tri_entropy_2(&seq), lz);
}

/* ------------------------------------------------------------------ */
/* the delta sweep: which two levels make C rare, which make it useful  */
/* ------------------------------------------------------------------ */
static void sweep(void)
{
    hdr("7. delta sweep (same 200000 x samples, re-sliced)");
    printf("  delta      P(L)     P(C)     P(R)   H1      LZ78      forbidden\n");
    for (double d = 0.25; d <= 16.0; d *= 2.0) {
        unsigned long occ[3] = { 0 }, cnt[3][3];
        long ph = 0;
        double h1, lz;
        char forb[32] = { 0 };
        slice(d);
        for (long i = 0; i < seq.n; i++) occ[seq.s[i]]++;
        tri_transitions(&seq, cnt);
        h1 = tri_entropy_1(&seq);
        lz = tri_lz_rate(&seq, 50000, &ph);
        {
            int any = 0;
            for (int i = 0; i < 3; i++)
                for (int j = 0; j < 3; j++)
                    if (tri_forbidden(cnt, i, j, 30)) {
                        char b[8];
                        snprintf(b, sizeof b, "%s%s ", NM[i], NM[j]);
                        strncat(forb, b, sizeof(forb) - strlen(forb) - 1);
                        any = 1;
                    }
            if (!any) snprintf(forb, sizeof forb, "none");
        }
        printf("  %5.2f   %.4f   %.4f   %.4f   %.4f  %.6f   %s\n", d,
               (double)occ[0] / seq.n, (double)occ[1] / seq.n, (double)occ[2] / seq.n,
               h1, lz, forb);
    }
}

/* ------------------------------------------------------------------ */

/* ------------------------------------------------------------------ */
/* grammar vs clock: is L->R forbidden by the attractor or by dt?      */
/* ------------------------------------------------------------------ */
static void decimate(void)
{
    hdr("8. the forbidden transition is a property of the SAMPLING RATE");
    slice(DELTA);   /* make sure we are on the delta = 1 slice */
    printf("the 200000-symbol delta=1 stream re-sampled every k-th symbol:\n");
    printf("   k   samples   P(L->R)   P(R->L)   P(C)     H1      #L->R  #R->L\n");
    for (int k = 1; k <= 512; k *= 2) {
        triseq_t *d = (triseq_t *)malloc(sizeof(triseq_t));
        unsigned long cnt[3][3], occ[3] = { 0 };
        long rowL, rowR;

        if (!d) return;
        d->n = 0;
        for (long i = 0; i < seq.n; i += k) d->s[d->n++] = seq.s[i];

        tri_transitions(d, cnt);
        for (long i = 0; i < d->n; i++) occ[d->s[i]]++;
        rowL = (long)(cnt[0][0] + cnt[0][1] + cnt[0][2]);
        rowR = (long)(cnt[2][0] + cnt[2][1] + cnt[2][2]);
        printf(" %3d  %8d   %8.5f  %8.5f  %7.4f  %6.4f    %4lu     %4lu\n", k,
               (int)d->n,
               rowL ? (double)cnt[0][2] / (double)rowL : -1.0,
               rowR ? (double)cnt[2][0] / (double)rowR : -1.0,
               (double)occ[1] / (double)d->n, tri_entropy_1(d),
               cnt[0][2], cnt[2][0]);
        free(d);
    }
    printf("reading: a C passage lasts ~%d samples on average, so once the stride\n"
           "         exceeds that the sampler jumps lobe to lobe and the\n"
           "         three-letter grammar collapses to a two-letter one.\n",
           (int)(0.145 / (double)DT));
    slice(DELTA);
}

/* ------------------------------------------------------------------ */
/* how many words of length N does the language actually contain?      */
/* ------------------------------------------------------------------ */
static void words(void)
{
    hdr("9. size of the admissible language");
    printf("   N   words seen   of 3^N   fraction   words containing LR/RL\n");
    for (int N = 1; N <= 12; N++) {
        long nb = 1;
        long seen = 0;
        unsigned char *flag;

        for (int i = 0; i < N; i++) nb *= 3;
        flag = (unsigned char *)calloc((size_t)nb, 1);
        if (!flag) return;

        for (long i = 0; i + N <= seq.n; i++) {
            long idx = 0;
            for (int k = 0; k < N; k++) idx = idx * 3 + seq.s[i + k];
            flag[idx] = 1;
        }
        for (long j = 0; j < nb; j++) seen += flag[j];
        printf(" %3d  %10ld   %7ld   %8.5f", N, seen, nb, (double)seen / nb);
        if (N <= 12) {
            /* count words that are forbidden purely by the 2-gram grammar:
             * words avoiding LR and RL are the only survivors. */
            long ok = 0;
            for (long j = 0; j < nb; j++) {
                long w = j;
                int bad = 0, prev = -1;
                for (int k = N - 1; k >= 0; k--) {
                    int d = (int)(w % 3);
                    w /= 3;
                    if (prev >= 0 && ((prev == 0 && d == 2) || (prev == 2 && d == 0))) bad = 1;
                    prev = d;
                }
                if (!bad) ok++;
            }
            printf("   %ld allowed by 2-gram", ok);
        }
        printf("\n");
        free(flag);
    }
}

/* ------------------------------------------------------------------ */
/* the 27-letter stream watch.c actually observes (x, y, z at +-1)     */
/* ------------------------------------------------------------------ */
static void watcher(void)
{
    triseq_t k27;
    static unsigned char s27[NSAMP];
    long occ[27] = { 0 };
    long distinct = 0, sym = 0;
    lz_stream_t lz;
    double h1 = 0.0, h2 = 0.0;
    unsigned long c2[27][27];

    hdr("10. the 27-letter stream watch.c observes: sym = a*9 + b*3 + d");
    /* rebuild the same trajectory, one symbol per step, three channels */
    {
        lz_state_f_t s;
        long cnt[3][3];
        unsigned long t2[27][27];

        lz_init_f(&s, 1.0f, 1.0f, 1.0f);
        for (int i = 0; i < BURN_IN; i++) lz_step_f(&s, DT);
        k27.n = 0;
        for (int i = 0; i < NSAMP; i++) {
            int a, b, d;
            lz_step_f(&s, DT);
            a = tri_classify((double)s.x, DELTA);
            b = tri_classify((double)s.y, DELTA);
            d = tri_classify((double)s.z, DELTA);
            s27[i] = (unsigned char)(a * 9 + b * 3 + d);
            k27.s[k27.n++] = s27[i];
        }
        (void)cnt;
        (void)t2;
    }

    for (long i = 0; i < k27.n; i++) occ[k27.s[i]]++;
    for (int i = 0; i < 27; i++) if (occ[i]) distinct++;

    for (int i = 0; i < 27; i++) {
        if (!occ[i]) continue;
        {
            double p = (double)occ[i] / k27.n;
            h1 -= p * log2(p);
        }
    }

    for (int i = 0; i < 27; i++) for (int j = 0; j < 27; j++) c2[i][j] = 0;
    for (long i = 1; i < k27.n; i++) c2[k27.s[i - 1]][k27.s[i]]++;
    for (int i = 0; i < 27; i++) for (int j = 0; j < 27; j++) if (c2[i][j]) {
        double p = (double)c2[i][j] / (k27.n - 1);
        h2 -= p * log2(p);
    }

    printf("distinct symbols seen: %ld of 27\n", distinct);
    printf("H1 = %.4f bits/symbol   H2 = %.4f bits (joint of 2-gram)\n", h1, h2);
    printf("top symbols (a b d -> count):\n");
    for (int rank = 0; rank < 6; rank++) {
        int best = -1;
        for (int i = 0; i < 27; i++) if (occ[i] > 0 && (best < 0 || occ[i] > occ[best])) best = i;
        if (best < 0) break;
        printf("  %d %d %d -> %8ld  (%.4f)\n",
               best / 9, (best / 3) % 3, best % 3, occ[best],
               (double)occ[best] / k27.n);
        occ[best] = -occ[best];
    }
    for (int i = 0; i < 27; i++) if (occ[i] < 0) occ[i] = -occ[i];

    /* the firmware's own estimator: streaming LZ78 in 2048-symbol blocks */
    if (lz_stream_init(&lz, 2048) == 0) {
        lz_stream_set_block(&lz, 2048);
        for (long i = 0; i < k27.n; i++) lz_stream_push(&lz, k27.s[i]);
        printf("watch.c LZ78 (block=2048, %ld blocks): rate = %.4f bits/symbol, "
               "saturated = %d\n", lz.blocks, lz_stream_rate(&lz), lz.saturated);
        lz_stream_free(&lz);
    }
    dump_stream("stream27.bin", s27, k27.n);
    (void)sym;
}

/* ------------------------------------------------------------------ */
/* write the symbol streams out so an external compressor can bound h  */
/* ------------------------------------------------------------------ */
static void dump_stream(const char *path, const unsigned char *s, long n)
{
    FILE *f = fopen(path, "wb");
    if (!f) { printf("could not write %s\n", path); return; }
    fwrite(s, 1, (size_t)n, f);
    fclose(f);
    printf("wrote %s (%ld bytes)\n", path, n);
}

int main(void)
{
    hdr("1. largest Lyapunov exponent -- core/chaos.c lz_lyapunov_max as shipped");
    printf("dt=0.005 steps=20000  renorm=1  -> %.6f\n", lz_lyapunov_max(0.005, 20000, 1));
    printf("dt=0.005 steps=20000  renorm=10 -> %.6f\n", lz_lyapunov_max(0.005, 20000, 10));
    printf("dt=0.001 steps=100000 renorm=1  -> %.6f\n", lz_lyapunov_max(1e-3, 100000, 1));
    printf("dt=0.001 steps=100000 renorm=10 -> %.6f\n", lz_lyapunov_max(1e-3, 100000, 10));
    printf("documented reference in chaos.h: ~0.9056\n");
    printf("lambda_max/ln2 = %.4f bits per time unit  (KS entropy of the flow)\n",
           0.9056 / log(2.0));
    printf("lambda_max/ln2 * dt = %.6f bits per symbol at dt=0.005\n",
           0.9056 / log(2.0) * (double)DT);

    run_trajectory();

    hdr("2. ternary slice at delta = 1.0, one symbol per RK4 step");
    slice(DELTA);
    report_slice(DELTA, 1);
    dwell();
    visits();
    balanced();
    faithfulness();

    quantiser();
    sweep();
    decimate();
    words();
    watcher();

    hdr("11. symbol streams written out for an external compressor");
    dump_stream("stream3.bin", seq.s, seq.n);

    hdr("12. reference numbers for the comparison");
    printf("lambda_max = 0.9056 /t.u.     h_KS = 1.3068 bits/t.u.\n");
    printf("dt = 0.005 -> a generating partition would show %.6f bits/symbol\n",
           1.3068 * 0.005);
    printf("a 200000-symbol stream therefore carries at most %.0f bits\n",
           1.3068 * NSAMP * 0.005);
    return 0;
}
