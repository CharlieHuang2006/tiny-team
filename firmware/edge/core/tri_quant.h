/*
 * tri_quant -- sample-rate ternary quantiser.
 *
 * The bench's closed loop (bench_main.c: loop_step) moves two thresholds once
 * per 2048 symbols.  That is right when the distribution is part of the object
 * under study, and useless for an external stream that will not wait for a
 * control block.  This is the sample-rate counterpart: the same target (one
 * third of the mass in each of the three bins), reached by P2 -- the
 * piecewise-parabolic quantile estimator of Jain & Chlamtac (1985).
 *
 * Cost is O(1) per sample and constant memory: five markers per channel.
 * Platform-free, like chaos.c: it must compile unchanged for the host and for
 * esp32s3.
 *
 * Why float and not double: the esp32s3 has a single-precision FPU and no
 * FP64 unit, so every double operation is a libgcc soft-float call.  Measured
 * on the board, the double version ran at 5.2 k samples/s and starved the
 * engine it was supposed to observe; the float version is what makes the
 * quantiser cheap enough to sit inside a 76 k sample/s stream.  Float gives
 * 24 bits of mantissa against a threshold that only has to be good to 1e-3 of
 * the span, and the forgetting counter is bounded, so the loss is not felt.
 *
 * Two deliberate departures from the textbook algorithm, both of which matter
 * on a security stream:
 *
 *   1. Forgetting.  P2 assumes a stationary distribution; a radio
 *      neighbourhood is not stationary.  `nmax` caps the counter, after which
 *      marker positions are halved, so the estimate tracks drift instead of
 *      averaging over all history.
 *
 *   2. Degeneracy.  When the two thresholds collapse onto each other (many
 *      tied samples -- RSSI reported in whole dBm, frame lengths clustering on
 *      a handful of values) the stream cannot be split into three, and the
 *      quantiser says so through `degenerate` instead of emitting trits that
 *      mean nothing.  Reporting "I cannot see" is the only honest output;
 *      a silent random trit would disguise blindness as vision.
 */
#pragma once

#include <stdint.h>

#define TRIQ_MARKS  5
#define TRIQ_NMAX   8192

typedef struct {
    float    q[TRIQ_MARKS];  /* markers: min, q1/3, median, q2/3, max */
    long     n[TRIQ_MARKS];  /* current position of each marker       */
    long     count;          /* samples absorbed, capped by forgetting */
    long     nmax;           /* forgetting horizon                    */
    int      warm;           /* samples used to seed the five markers */
    uint32_t bad;            /* non-finite samples refused            */
    uint16_t adapt;          /* recompute markers every Nth sample    */
    uint16_t atick;          /* samples since the last recomputation  */
    uint8_t  trit;           /* last trit emitted                     */
    uint8_t  degenerate;     /* thresholds collapsed onto each other  */
} triq_t;

void    triq_init(triq_t *q);
/* `nmax` is the forgetting horizon, and it is a TIME, not a count: set it to
 * about (source rate x the window you are willing to average over).  At the
 * bench engine's 72 k symbols/s, TRIQ_NMAX (8192) is only 0.11 s, which is far
 * too short for a stationary stream; at a radio's 10^3 frames/s the same 8192
 * is 8 s, which is about right. */
void    triq_init_n(triq_t *q, long nmax);

/* Decimate the adaptation, not the classification.
 *
 * The parabolic step is ~330 instructions per channel and is 82 % of what the
 * observer costs on the board (measured: 1930 of 2354 cycles per sample over
 * three channels).  Recomputing the markers on every sample buys nothing -- the
 * thresholds only have to follow the stream's slow drift, and sliding them
 * costs exactly what standing still costs.  So `every` > 1 recomputes them
 * every Nth sample and lets the other N-1 through a plain two-compare bin_of().
 *
 * What is NOT decimated: the trit emitted for each sample.  Every sample is
 * still classified against the current thresholds, so the symbol stream keeps
 * its adjacency and R1 keeps its timing resolution.  `every <= 1` (the default)
 * is the exact textbook estimator and is what the host tests check.
 *
 * Note the interaction with `nmax`: `count` only advances on a recomputation,
 * so the wall-clock forgetting horizon is nmax * every samples. */
void    triq_set_adapt(triq_t *q, uint16_t every);

/* Feed one sample.  Returns 0 (below), 1 (between) or 2 (above).
 * While the quantiser is still warming up everything falls in the middle bin,
 * which is the literal statement "no partition yet". */
uint8_t triq_push(triq_t *q, float v);

float   triq_lo(const triq_t *q);      /* lower threshold (q1/3)        */
float   triq_hi(const triq_t *q);      /* upper threshold (q2/3)        */
int     triq_ready(const triq_t *q);   /* 1 once all five markers are set */
