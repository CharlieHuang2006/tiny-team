/*
 * Ternary symbolic dynamics.
 *
 * The Lorenz attractor has two lobes. A two-valued partition (left / right)
 * forces every state into one of them, but the orbit must cross a
 * neighbourhood of x=0 to get from one lobe to the other. That crossing
 * region belongs to neither side.
 *
 * So the natural alphabet has three symbols:
 *
 *      L : x < -delta      the left lobe
 *      C : |x| <= delta    the passage between lobes
 *      R : x >  +delta     the right lobe
 *
 * C is the "third value" -- the state that is not L and not R.
 */
#pragma once

#include <stddef.h>   /* size_t: this header is meant to be platform-free */

#define TRI_ALPHABET 3
#define TRI_MAX      1048576

typedef struct {
    unsigned char s[TRI_MAX];
    int           n;
} triseq_t;

void tri_clear(triseq_t *t);
void tri_push(triseq_t *t, int v);

/* Same, but for an alphabet of size K (e.g. K=9 for a 2-D ternary code). */
void tri_push_k(triseq_t *t, int v, int K);

/* 0 = L, 1 = C, 2 = R */
int tri_classify(double x, double delta);

/* cnt[i][j] = number of times symbol j immediately followed symbol i */
void tri_transitions(const triseq_t *t, unsigned long cnt[TRI_ALPHABET][TRI_ALPHABET]);

/* A transition is called forbidden when it never occurs although the source
 * symbol occurred at least `min_evidence` times. */
int tri_forbidden(const unsigned long cnt[TRI_ALPHABET][TRI_ALPHABET],
                  int i, int j, unsigned long min_evidence);

double tri_entropy_1(const triseq_t *t);
double tri_entropy_2(const triseq_t *t);

/* Balanced ternary: L = -1, C = 0, R = +1.  Returns the integer encoded by
 * the first `len` symbols, most significant first. */
long long tri_to_balanced(const triseq_t *t, int len);

/*
 * Faithfulness test.
 *
 * Group every occurrence of a length-N symbol pattern, and measure the spread
 * of the observable that follows it.  If the code is faithful (a generating
 * partition) this inner spread must shrink exponentially in N, at exactly the
 * entropy rate: each symbol adds `rate` bits of information and nothing more.
 *
 * `x[i]` must be the observable value that produced symbol `t->s[i]`.
 * Returns the pooled within-group standard deviation of x[i], measured across
 * all occurrences of the same length-N pattern, or < 0 on allocation failure.
 */
double tri_locate_sigma(const triseq_t *t, const double *x, int n_sym,
                        int N, long *out_samples);

/* Shannon entropy of the N-gram distribution.  The entropy *rate* is the
 * limit of H_n - H_{n-1}; comparing that limit against H2-H1 shows how much
 * the two-gram bound overestimates when the stream has long runs. */
double tri_entropy_n(const triseq_t *t, int n_sym, int N, long *out_samples);

/* Generalised to an alphabet of size K. */
double tri_entropy_n_k(const triseq_t *t, int n_sym, int N, int K,
                       long *out_samples);
double tri_locate_sigma_k(const triseq_t *t, const double *x, int n_sym,
                          int N, int K, long *out_samples);
/* Lempel-Ziv (LZ78) entropy-rate estimate:  h = c*log2(c)/n  bits per symbol.
 * Unlike the n-gram estimator this builds no table of order-N contexts, so it
 * is not capped by the alphabet size -- essential when the memory length of
 * the symbol stream exceeds what a 27^N histogram could hold. */
double tri_lz_rate(const triseq_t *t, int n_sym, long *out_phrases);

/* ------------------------------------------------------------------ */
/* streaming LZ78                                                      */
/* ------------------------------------------------------------------ */
/*
 * The batch estimator above needs the whole sequence resident, which caps it
 * at roughly 262144 symbols in 8 MB PSRAM.  The streaming form keeps only the
 * dictionary -- one node per distinct phrase -- so the sequence itself is
 * never stored and memory is O(dictionary) instead of O(sequence).
 *
 * Feeding n symbols costs the same parse; the rate is read at any time.
 */
typedef struct {
    void  *tab;         /* open-addressed edge table, (parent, symbol) -> child */
    size_t cap;         /* power of two */
    int    next_node;
    int    cur;
    long   n_seen;
    long   phrases;
    int    max_nodes;
    int    saturated;   /* dictionary hit max_nodes, no longer growing */

    /* Block mode.  When block_len > 0 the dictionary is flushed every
     * block_len symbols and the reported rate becomes an exponential average
     * of the per-block LZ78 estimates.  Memory is then O(block_len) instead
     * of O(n), so the stream may run forever: the dictionary can never fill.
     * The price is a cold start at each block boundary -- phrases are not
     * shared across blocks -- which biases the estimate slightly high. */
    int    block_len;
    int    in_block;
    long   block_phrases;
    long   blocks;
    double h_ema;
    double h_last;
} lz_stream_t;

int    lz_stream_init(lz_stream_t *s, int max_nodes);
void   lz_stream_set_block(lz_stream_t *s, int block_len);
void   lz_stream_free(lz_stream_t *s);
void   lz_stream_push(lz_stream_t *s, int sym);
double lz_stream_rate(const lz_stream_t *s);
