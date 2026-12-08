/*
 * chaos-slice P1 -- kernel and slicing primitives.
 *
 * This header is platform-free: it must compile unchanged for both the
 * ESP-IDF POSIX/Linux simulator and the real esp32s3 target.
 */
#pragma once

/* ------------------------------------------------------------------ */
/* kernel: Lorenz flow, RK4                                            */
/* ------------------------------------------------------------------ */

typedef struct {
    double x, y, z;
} lz_state_t;

void   lz_init(lz_state_t *s, double x, double y, double z);
void   lz_step(lz_state_t *s, double dt);
double lz_dist(const lz_state_t *a, const lz_state_t *b);

/* Criterion 1. Largest Lyapunov exponent, estimated by tracking two nearby
 * trajectories and renormalising the separation every `renorm_every` steps.
 * Lorenz reference value is about 0.9056. */
double lz_lyapunov_max(double dt, int steps, int renorm_every);

/* ------------------------------------------------------------------ */
/* slice: threshold-crossing sampler                                   */
/* ------------------------------------------------------------------ */
/*
 * This is the software stand-in for what a GPIO pin does on real hardware:
 * a comparison against a fixed level, producing an event the moment the
 * signal crosses it. On esp32s3 the crossing time is stamped by RMT with
 * 12.5 ns resolution; here we interpolate linearly inside one step, which
 * is the same information, obtained numerically.
 */
typedef struct {
    double threshold;
    double prev;
    int    have_prev;
    int    side;        /* side of the previous sample: +1 above, -1 below */
} xing_t;

void xing_init(xing_t *c, double threshold);

/* Feed one sample. Returns 1 and writes the sub-step crossing fraction in
 * [0,1] if the threshold was crossed since the previous sample, else 0. */
int xing_feed(xing_t *c, double cur, double *frac);

/* ------------------------------------------------------------------ */
/* symbol sequence: the output of a layer                              */
/* ------------------------------------------------------------------ */
/*
 * Each crossing flips the symbol at that threshold. The sequence of symbols
 * *between* events is what carries the dynamics -- this is symbolic
 * dynamics, the formal version of "a language with grammar but no words".
 */

#define SYM_MAX 8192
#define SYM_ALPHABET 16          /* symbols 0..15 */

typedef struct {
    unsigned char sym[SYM_MAX];
    int           n;
} symseq_t;

void   symseq_clear(symseq_t *s);
void   symseq_push(symseq_t *s, int v);
/* Shannon entropy of the symbol stream, and of its 2-gram. */
double symseq_entropy_1(const symseq_t *s);
double symseq_entropy_2(const symseq_t *s);

/* ------------------------------------------------------------------ */
/* single-precision kernel                                             */
/* ------------------------------------------------------------------ */
/*
 * ESP32-S3 has a single-precision FPU but no double one: every double
 * operation becomes a library call.  Measured on the board, 26.6 us/step
 * for double against 1.52 us/step for float on the same trajectory -- 17.5x.
 * The symbolic pipeline only ever compares values against thresholds, so
 * single precision costs nothing that matters here.
 */
typedef struct {
    float x, y, z;
} lz_state_f_t;

void lz_init_f(lz_state_f_t *s, float x, float y, float z);
void lz_step_f(lz_state_f_t *s, float dt);

/* ------------------------------------------------------------------ */
/* coupled stepping -- see couple.h for what this is for               */
/* ------------------------------------------------------------------ */
/*
 * Same RK4 as above, with a diffusive term g*(o - s) folded into the
 * derivative.  `o` is the partner's state at the top of the step and is held
 * constant across the four stages (zero-order hold).  Passing g = 0 must
 * reproduce lz_step_f bit for bit -- test_couple.c checks that, because a
 * coupling path that silently perturbs the uncoupled arm would contaminate
 * every control measurement.
 */
void lz_step_coupled(lz_state_t *s, const lz_state_t *o, double dt, double g);
void lz_step_f_coupled(lz_state_f_t *s, const lz_state_f_t *o, float dt, float g);
