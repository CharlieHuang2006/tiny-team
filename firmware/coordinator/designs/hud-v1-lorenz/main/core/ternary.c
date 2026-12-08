#include <math.h>
#include <stdlib.h>
#include "ternary.h"

#ifdef ESP_PLATFORM
#include "esp_heap_caps.h"
#endif

/*
 * The LZ dictionary is the only large randomly-accessed structure in this file,
 * so it is the only one that cares where it lives.
 *
 * On the esp32s3 a table in PSRAM is not merely slower, it is a shared
 * resource: the two bench engines already saturate the PSRAM bus with their own
 * 2 MB dictionaries, and a third table there slows *them* down as much as it
 * slows the observer.  Measured on hardware, the watcher's dictionary in PSRAM
 * cost engine L 71 % of its symbols/s.  Internal RAM costs one cycle per probe.
 *
 * The engines ask for far more than internal RAM holds, so they fall through to
 * the default allocator and keep their old behaviour unchanged.
 */
static void *lz_alloc(size_t n)
{
#ifdef ESP_PLATFORM
    void *p = heap_caps_malloc(n, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);

    if (p != NULL) {
        return p;
    }
#endif
    return malloc(n);
}

void tri_clear(triseq_t *t)
{
    t->n = 0;
}

void tri_push_k(triseq_t *t, int v, int K)
{
    if (t->n >= TRI_MAX) {
        return;
    }
    t->s[t->n++] = (unsigned char)((v % K + K) % K);
}

void tri_push(triseq_t *t, int v)
{
    tri_push_k(t, v, TRI_ALPHABET);
}

int tri_classify(double x, double delta)
{
    if (x > delta) {
        return 2;               /* R */
    }
    if (x < -delta) {
        return 0;               /* L */
    }
    return 1;                   /* C -- neither side */
}

void tri_transitions(const triseq_t *t, unsigned long cnt[TRI_ALPHABET][TRI_ALPHABET])
{
    for (int i = 0; i < TRI_ALPHABET; i++) {
        for (int j = 0; j < TRI_ALPHABET; j++) {
            cnt[i][j] = 0;
        }
    }
    for (int i = 1; i < t->n; i++) {
        cnt[t->s[i - 1]][t->s[i]]++;
    }
}

int tri_forbidden(const unsigned long cnt[TRI_ALPHABET][TRI_ALPHABET],
                  int i, int j, unsigned long min_evidence)
{
    unsigned long total = 0;

    for (int k = 0; k < TRI_ALPHABET; k++) {
        total += cnt[i][k];
    }
    if (total < min_evidence) {
        return 0;               /* not enough evidence to call it forbidden */
    }
    return cnt[i][j] == 0;
}

double tri_entropy_1(const triseq_t *t)
{
    unsigned long c[TRI_ALPHABET] = { 0, 0, 0 };
    double h = 0.0;

    if (t->n <= 0) {
        return 0.0;
    }
    for (int i = 0; i < t->n; i++) {
        c[t->s[i]]++;
    }
    for (int k = 0; k < TRI_ALPHABET; k++) {
        if (c[k] == 0) {
            continue;
        }
        double p = (double)c[k] / (double)t->n;
        h -= p * (log(p) / log(2.0));
    }
    return h;
}

double tri_entropy_2(const triseq_t *t)
{
    unsigned long c[TRI_ALPHABET][TRI_ALPHABET];
    unsigned long n = 0;
    double h = 0.0;

    tri_transitions(t, c);
    for (int i = 0; i < TRI_ALPHABET; i++) {
        for (int j = 0; j < TRI_ALPHABET; j++) {
            n += c[i][j];
        }
    }
    if (n == 0) {
        return 0.0;
    }
    for (int i = 0; i < TRI_ALPHABET; i++) {
        for (int j = 0; j < TRI_ALPHABET; j++) {
            if (c[i][j] == 0) {
                continue;
            }
            double p = (double)c[i][j] / (double)n;
            h -= p * (log(p) / log(2.0));
        }
    }
    return h;
}

long long tri_to_balanced(const triseq_t *t, int len)
{
    long long v = 0;

    if (len > t->n) {
        len = t->n;
    }
    for (int i = 0; i < len; i++) {
        int digit = (int)t->s[i] - 1;   /* L=-1, C=0, R=+1 */
        v = v * 3 + digit;
    }
    return v;
}

double tri_entropy_n_k(const triseq_t *t, int n_sym, int N, int K, long *out_samples)
{
    long nb = 1;

    if (N <= 0 || K < 2 || K > 64) {
        return -1.0;
    }
    for (int i = 0; i < N; i++) {
        nb *= K;
        if (nb > 4000000L) {
            return -1.0;
        }
    }
    if (n_sym > t->n) {
        n_sym = t->n;
    }

    {
        int *cnt = (int *)calloc((size_t)nb, sizeof(int));

        if (cnt == NULL) {
            return -1.0;
        }

        {
            long   total = 0;
            double h     = 0.0;

            for (int i = 0; i + N <= n_sym; i++) {
                int idx = 0;

                for (int k = 0; k < N; k++) {
                    idx = idx * K + (int)t->s[i + k];
                }
                cnt[idx]++;
                total++;
            }

            if (total == 0) {
                free(cnt);
                return -1.0;
            }
            for (long j = 0; j < nb; j++) {
                if (cnt[j] == 0) {
                    continue;
                }
                double p = (double)cnt[j] / (double)total;

                h -= p * (log(p) / log(2.0));
            }
            free(cnt);

            if (out_samples != NULL) {
                *out_samples = total;
            }
            return h;
        }
    }
}

double tri_entropy_n(const triseq_t *t, int n_sym, int N, long *out_samples)
{
    return tri_entropy_n_k(t, n_sym, N, TRI_ALPHABET, out_samples);
}

double tri_locate_sigma_k(const triseq_t *t, const double *x, int n_sym,
                          int N, int K, long *out_samples)
{
    long nb = 1;

    if (N <= 0 || K < 2 || K > 64) {
        return -1.0;
    }
    for (int i = 0; i < N; i++) {
        nb *= K;
        if (nb > 4000000L) {
            return -1.0;
        }
    }
    if (n_sym > t->n) {
        n_sym = t->n;
    }

    {
        int    *cnt   = (int *)calloc((size_t)nb, sizeof(int));
        double *sum   = (double *)calloc((size_t)nb, sizeof(double));
        double *sumsq = (double *)calloc((size_t)nb, sizeof(double));

        if (cnt == NULL || sum == NULL || sumsq == NULL) {
            free(cnt);
            free(sum);
            free(sumsq);
            return -1.0;
        }

        for (int i = 0; i + N < n_sym; i++) {
            int idx = 0;

            for (int k = 0; k < N; k++) {
                idx = idx * K + (int)t->s[i + k];
            }
            cnt[idx]++;
            sum[idx]   += x[i];
            sumsq[idx] += x[i] * x[i];
        }

        {
            double wvar = 0.0;
            long   wn   = 0;

            for (long j = 0; j < nb; j++) {
                if (cnt[j] < 2) {
                    continue;
                }
                double m = sum[j] / (double)cnt[j];
                double v = sumsq[j] / (double)cnt[j] - m * m;

                if (v < 0.0) {
                    v = 0.0;
                }
                wvar += v * (double)cnt[j];
                wn   += cnt[j];
            }

            free(cnt);
            free(sum);
            free(sumsq);

            if (out_samples != NULL) {
                *out_samples = wn;
            }
            if (wn == 0) {
                return -1.0;
            }
            return sqrt(wvar / (double)wn);
        }
    }
}

double tri_locate_sigma(const triseq_t *t, const double *x, int n_sym,
                        int N, long *out_samples)
{
    long nb = 1;

    if (N <= 0 || N > 12) {
        return -1.0;
    }
    for (int i = 0; i < N; i++) {
        nb *= TRI_ALPHABET;
    }
    if (n_sym > t->n) {
        n_sym = t->n;
    }

    int    *cnt   = (int *)calloc((size_t)nb, sizeof(int));
    double *sum   = (double *)calloc((size_t)nb, sizeof(double));
    double *sumsq = (double *)calloc((size_t)nb, sizeof(double));

    if (cnt == NULL || sum == NULL || sumsq == NULL) {
        free(cnt);
        free(sum);
        free(sumsq);
        return -1.0;
    }

    for (int i = 0; i + N < n_sym; i++) {
        int idx = 0;

        for (int k = 0; k < N; k++) {
            idx = idx * TRI_ALPHABET + (int)t->s[i + k];
        }
        cnt[idx]++;
        sum[idx]   += x[i];
        sumsq[idx] += x[i] * x[i];
    }

    {
        double wvar = 0.0;
        long   wn   = 0;

        for (long j = 0; j < nb; j++) {
            if (cnt[j] < 2) {
                continue;
            }
            double m = sum[j] / (double)cnt[j];
            double v = sumsq[j] / (double)cnt[j] - m * m;

            if (v < 0.0) {
                v = 0.0;
            }
            wvar += v * (double)cnt[j];
            wn   += cnt[j];
        }

        free(cnt);
        free(sum);
        free(sumsq);

        if (out_samples != NULL) {
            *out_samples = wn;
        }
        if (wn == 0) {
            return -1.0;
        }
        return sqrt(wvar / (double)wn);
    }
}

typedef struct {
    long key;
    int  child;
} lz_slot_t;

double tri_lz_rate(const triseq_t *t, int n_sym, long *out_phrases)
{
    if (n_sym > t->n) {
        n_sym = t->n;
    }
    if (n_sym < 2) {
        return -1.0;
    }

    size_t cap = 1;

    while (cap < (size_t)n_sym * 2u) {
        cap <<= 1;
    }

    lz_slot_t *tab = (lz_slot_t *)malloc(cap * sizeof(lz_slot_t));

    if (tab == NULL) {
        return -1.0;
    }
    for (size_t i = 0; i < cap; i++) {
        tab[i].key   = -1;
        tab[i].child = -1;
    }

    int  next_node = 1;
    long phrases   = 0;
    int  node      = 0;
    int  i         = 0;

    while (i < n_sym) {
        long   key = ((long)node << 8) | (long)t->s[i];
        size_t h   = (size_t)(((unsigned long)key * 2654435761UL) >> 7) & (cap - 1u);
        int    child = -1;

        while (tab[h].child != -1) {
            if (tab[h].key == key) {
                child = tab[h].child;
                break;
            }
            h = (h + 1u) & (cap - 1u);
        }

        if (child >= 0) {
            node = child;
        } else {
            tab[h].key   = key;
            tab[h].child = next_node++;
            phrases++;
            node = 0;
        }
        i++;
    }

    free(tab);

    if (out_phrases != NULL) {
        *out_phrases = phrases;
    }
    if (phrases < 2) {
        return 0.0;
    }

    return ((double)phrases * log((double)phrases) / log(2.0)) / (double)n_sym;
}

/* ------------------------------------------------------------------ */
/* streaming LZ78                                                      */
/* ------------------------------------------------------------------ */

int lz_stream_init(lz_stream_t *s, int max_nodes)
{
    size_t cap = 1;

    if (max_nodes < 16) {
        return -1;
    }
    while (cap < (size_t)max_nodes * 2u) {
        cap <<= 1;
    }

    lz_slot_t *tab = (lz_slot_t *)lz_alloc(cap * sizeof(lz_slot_t));

    if (tab == NULL) {
        return -1;
    }
    for (size_t i = 0; i < cap; i++) {
        tab[i].key   = -1;
        tab[i].child = -1;
    }

    s->tab        = tab;
    s->cap        = cap;
    s->next_node  = 1;
    s->cur        = 0;
    s->n_seen     = 0;
    s->phrases    = 0;
    s->max_nodes  = max_nodes;
    s->saturated  = 0;

    s->block_len     = 0;
    s->in_block      = 0;
    s->block_phrases = 0;
    s->blocks        = 0;
    s->h_ema         = 0.0;
    s->h_last        = 0.0;
    return 0;
}

void lz_stream_set_block(lz_stream_t *s, int block_len)
{
    s->block_len     = (block_len > 0) ? block_len : 0;
    s->in_block      = 0;
    s->block_phrases = 0;
    s->blocks        = 0;
    s->h_ema         = 0.0;
    s->h_last        = 0.0;
}

static void lz_stream_reset(lz_stream_t *s)
{
    lz_slot_t *tab = (lz_slot_t *)s->tab;

    for (size_t i = 0; i < s->cap; i++) {
        tab[i].key   = -1;
        tab[i].child = -1;
    }
    s->next_node     = 1;
    s->cur           = 0;
    s->in_block      = 0;
    s->block_phrases = 0;
    s->saturated     = 0;
}

void lz_stream_free(lz_stream_t *s)
{
    free(s->tab);
    s->tab = NULL;
}

void lz_stream_push(lz_stream_t *s, int sym)
{
    lz_slot_t *tab = (lz_slot_t *)s->tab;

    if (tab == NULL) {
        return;
    }

    const long key = ((long)s->cur << 8) | (long)sym;
    size_t     h   = (size_t)(((unsigned long)key * 2654435761UL) >> 7) & (s->cap - 1u);
    int        child = -1;

    while (tab[h].child != -1) {
        if (tab[h].key == key) {
            child = tab[h].child;
            break;
        }
        h = (h + 1u) & (s->cap - 1u);
    }

    if (child >= 0) {
        s->cur = child;
    } else if (s->next_node < s->max_nodes) {
        tab[h].key   = key;
        tab[h].child = s->next_node++;
        s->phrases++;
        s->block_phrases++;
        s->cur = 0;
    } else {
        /* Dictionary full: keep matching, stop growing.  The rate estimate
         * then drifts low, which is visible through `saturated`. */
        s->saturated = 1;
        s->cur       = 0;
    }
    s->n_seen++;

    if (s->block_len > 0 && ++s->in_block >= s->block_len) {
        const double bp = (double)s->block_phrases;
        const double h  = (bp > 1.0)
                          ? (bp * (log(bp) / log(2.0))) / (double)s->block_len
                          : 0.0;

        s->h_last = h;
        s->h_ema  = (s->blocks == 0) ? h : (0.75 * s->h_ema + 0.25 * h);
        s->blocks++;
        lz_stream_reset(s);   /* block boundary: flush, keep counting */
    }
}

double lz_stream_rate(const lz_stream_t *s)
{
    if (s->block_len > 0) {
        return (s->blocks > 0) ? s->h_ema : 0.0;
    }
    if (s->n_seen < 2 || s->phrases < 2) {
        return 0.0;
    }
    return ((double)s->phrases * log((double)s->phrases) / log(2.0))
           / (double)s->n_seen;
}
