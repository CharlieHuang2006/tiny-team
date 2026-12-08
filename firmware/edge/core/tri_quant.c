/*
 * tri_quant -- P2 quantile estimator, one triple per channel.
 * See tri_quant.h for why this exists and what it deliberately does not do.
 */
#include "tri_quant.h"

#include <float.h>
#include <string.h>

#define P_LO   0.33333333f
#define P_MID  0.5f
#define P_HI   0.66666667f

void triq_init_n(triq_t *q, long nmax)
{
    memset(q, 0, sizeof(*q));
    q->nmax = (nmax > 8) ? nmax : 8;
    q->trit = 1;
}

void triq_init(triq_t *q)
{
    triq_init_n(q, TRIQ_NMAX);
}

void triq_set_adapt(triq_t *q, uint16_t every)
{
    q->adapt = (every > 1) ? every : 1;
    q->atick = 0;
}

int triq_ready(const triq_t *q)
{
    return q->warm >= TRIQ_MARKS;
}

float triq_lo(const triq_t *q)
{
    return q->q[1];
}

float triq_hi(const triq_t *q)
{
    return q->q[3];
}

/* Insertion sort; five elements, called once. */
static void sort5(float *a)
{
    for (int i = 1; i < TRIQ_MARKS; i++) {
        float v = a[i];
        int j = i - 1;
        while (j >= 0 && a[j] > v) {
            a[j + 1] = a[j];
            j--;
        }
        a[j + 1] = v;
    }
}

/* Same convention as the bench's inline cut in bench_main.c: the middle bin is
 * closed on its upper bound, so the three bins together cover the line. */
static uint8_t bin_of(const triq_t *q, float v)
{
    if (v < q->q[1]) return 0;
    if (v <= q->q[3]) return 1;
    return 2;
}

/* Halve every marker position so the estimator keeps tracking drift.  The
 * first marker stays at 1 and the rest are pushed up to stay ordered. */
static void forget(triq_t *q)
{
    for (int i = 0; i < TRIQ_MARKS; i++) {
        q->n[i] = 1 + (q->n[i] - 1) / 2;
    }
    for (int i = 1; i < TRIQ_MARKS; i++) {
        if (q->n[i] <= q->n[i - 1]) q->n[i] = q->n[i - 1] + 1;
    }
    q->count = q->count / 2;
    if (q->count < TRIQ_MARKS) q->count = TRIQ_MARKS;
}

/* Degeneracy is "the two thresholds cannot be told apart at the scale of this
 * stream", not "they are bit-identical": P2 converges onto a heavy atom from
 * both sides and settles a few thousandths of the span short of it.
 *
 * Measured (bench/tools/test_tri_quant.c, T3b): a value holding the whole
 * middle third leaves gap/span = 5.85e-4, while a real partition leaves about
 * 0.33.  The threshold sits 5x above the tie equilibrium and 100x below a real
 * split, so neither side is close.
 *
 * Occupancy cannot replace this test: T3b's three bins come out 30.0 / 40.1 /
 * 29.9 %, which looks perfectly healthy.  Only the gap reveals that the middle
 * bin is a single value wearing a costume. */
#define TRIQ_DEGEN_EPS 3e-3f

static void set_degenerate(triq_t *q)
{
    float span = q->q[4] - q->q[0];
    float gap  = q->q[3] - q->q[1];
    q->degenerate = (span <= 0.0f || gap <= TRIQ_DEGEN_EPS * span) ? 1 : 0;
}

uint8_t triq_push(triq_t *q, float v)
{
    /* Refuse non-finite input rather than poisoning q[0] or q[4] forever. */
    if (!(v == v) || v > FLT_MAX || v < -FLT_MAX) {
        q->bad++;
        return q->trit;
    }

    if (q->warm < TRIQ_MARKS) {
        q->q[q->warm++] = v;
        if (q->warm == TRIQ_MARKS) {
            sort5(q->q);
            for (int i = 0; i < TRIQ_MARKS; i++) q->n[i] = i + 1;
            q->count = TRIQ_MARKS;
            set_degenerate(q);
        }
        q->trit = 1;
        return q->trit;
    }

    /* Decimated adaptation: the markers must follow the stream's drift, not
     * every sample.  Classification below is untouched -- each sample is still
     * placed against the current thresholds, so the symbol stream keeps its
     * adjacency and R1 its timing resolution. */
    if (q->adapt > 1 && ++q->atick < q->adapt) {
        q->trit = q->degenerate ? 1 : bin_of(q, v);
        return q->trit;
    }
    q->atick = 0;

    q->count++;

    /* Which cell did the sample fall into? */
    int cell;
    if (v < q->q[0]) {
        q->q[0] = v;
        cell = 0;
    } else if (v > q->q[4]) {
        q->q[4] = v;
        cell = 3;
    } else {
        cell = 3;
        for (int i = 1; i < TRIQ_MARKS - 1; i++) {
            if (v <= q->q[i]) {
                cell = i - 1;
                break;
            }
        }
    }
    for (int i = cell + 1; i < TRIQ_MARKS; i++) q->n[i]++;

    /* Desired positions, then the parabolic step. */
    float nd[TRIQ_MARKS];
    float k = (float)q->count;
    nd[0] = 1.0f;
    nd[1] = 1.0f + (k - 1.0f) * P_LO;
    nd[2] = 1.0f + (k - 1.0f) * P_MID;
    nd[3] = 1.0f + (k - 1.0f) * P_HI;
    nd[4] = k;

    for (int i = 1; i < TRIQ_MARKS - 1; i++) {
        float d = nd[i] - (float)q->n[i];
        int up  = (d >= 1.0f && q->n[i + 1] - q->n[i] > 1);
        int dn  = (d <= -1.0f && q->n[i] - q->n[i - 1] > 1);
        if (!up && !dn) continue;

        int    sg = (d >= 0.0f) ? 1 : -1;
        float dc = (float)sg;   /* the step uses sign(d), never its magnitude */
        float dh = (float)(q->n[i + 1] - q->n[i]);
        float dl = (float)(q->n[i] - q->n[i - 1]);
        float qp = q->q[i] + dc / (dh + dl) *
                    (((dl + dc) * (q->q[i + 1] - q->q[i])) / dh +
                     ((dh - dc) * (q->q[i] - q->q[i - 1])) / dl);

        if (qp > q->q[i - 1] && qp < q->q[i + 1]) {
            q->q[i] = qp;                        /* parabolic  */
        } else {
            q->q[i] = q->q[i] + (float)sg *     /* linear fallback */
                      (q->q[i + sg] - q->q[i]) / (float)(q->n[i + sg] - q->n[i]);
        }
        q->n[i] += sg;
    }

    if (q->count >= q->nmax) forget(q);

    set_degenerate(q);
    q->trit = q->degenerate ? 1 : bin_of(q, v);
    return q->trit;
}
