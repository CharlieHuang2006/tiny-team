/*
 * watch -- the observer that runs on the transducer.
 *
 * Three channels of scalar input become three trits (tri_quant), the trits
 * become one symbol of a 27-letter alphabet (the product code the bench has
 * always used: sym = a*9 + b*3 + d), and four rules look at the resulting
 * stream.  Nothing here predicts anything, fits anything or knows what a frame
 * is: the only claim is "this stream still comes from the same generator as the
 * baseline", and it is tested by counting.
 *
 *     R1  a transition that never occurred in the baseline now occurs
 *     R2  the LZ78 phrase rate falls below the baseline floor for a while
 *     R3  too many symbols appear that the baseline never contained
 *     R4  the source goes silent
 *
 * R1 is deliberately computed on the per-channel 3x3 counts, not on the 27x27
 * product: tri_forbidden() only knows a 3-symbol alphabet, and at a radio's
 * 10^3 frames/s a 729-cell table is too sparse to say anything.  The 27x27
 * histogram is kept for the entropy rate and for display.
 *
 * Everything here is platform-free so the rules can be tested on the host
 * before firmware is touched.
 */
#pragma once

#include <stdint.h>

#include "ternary.h"
#include "tri_quant.h"

#define WATCH_CH     3
#define WATCH_SYMS   (3 * 3 * 3)

/* rule ids -- these end up in the log record, so they must not move */
#define WATCH_R_FORBID  1
#define WATCH_R_RATE    2
#define WATCH_R_NOVEL   3
#define WATCH_R_SILENT  4

/* Defaults.  They are not magic: min_evidence is chosen so that R1 needs about
 * a quarter second of a 10^3 frames/s source before it may speak (see the
 * design doc, section 5.3).
 *
 * They are DEFAULTS, not the definition of the rules: every one of them is a
 * statement about the source's rate, so a source that emits at 10 Hz cannot be
 * judged with numbers measured at 10^3 Hz.  See watch_cfg_t and
 * watch_cfg_radio_10hz() -- at 10 Hz a 2048-symbol block is 204 s, and R2/R3/R4
 * would be reporting the shape of the block, not the shape of the stream. */
#define WATCH_MIN_EVID    30
#define WATCH_COOL_US     (60LL * 1000000LL)
#define WATCH_HOLD_US     (10LL * 1000000LL)
#define WATCH_SILENT_US   (30LL * 1000000LL)
#define WATCH_NOVEL_WIN   1024
#define WATCH_NOVEL_MAX   0.15
#define WATCH_RATE_SIGMA  3.0
#define WATCH_EV_RING     16

/* Per-instance rule timing.  Everything here has units of the SOURCE's clock,
 * so it has to travel with the instance rather than live in the translation
 * unit.  Two observers on one board (a phone lane and a laptop lane) may need
 * two different sets of these at the same time. */
typedef struct {
    long          nmax;      /* tri_quant forgetting horizon, samples        */
    long          block_len; /* LZ78 block, symbols; 0 = no blocks, no R2    */
    long          novel_win; /* R3 window, symbols                           */
    unsigned long min_evid;  /* R1: baseline row count needed to speak       */
    int64_t       cool_us;   /* R1 cooldown                                  */
    int64_t       hold_us;   /* R2: how long the rate must stay below floor   */
    int64_t       silent_us; /* R4: silence that counts as silence            */
} watch_cfg_t;

typedef struct {
    int           rule;
    int           ch;        /* 0..2 for R1..R3; -1 for R4 */
    int           a, b;      /* trit transition that fired R1, else -1 */
    unsigned long n;         /* evidence count                    */
    double        ma, mb;    /* metrics: seen vs baseline         */
    int64_t       t_us;
    int           repeats;   /* suppressed by cooldown since last record */
} watch_ev_t;

typedef struct {
    triq_t   q[WATCH_CH];
    long     nmax;

    /* Rule timing, copied from watch_cfg_t.  A source's rate is part of the
     * measurement, so these are data, not compile-time constants. */
    long          novel_win;
    unsigned long min_evid;
    int64_t       cool_us;
    int64_t       hold_us;
    int64_t       silent_us;

    uint32_t h1[WATCH_SYMS];
    uint32_t h2[WATCH_SYMS * WATCH_SYMS];

    unsigned long cnt3[WATCH_CH][3][3];
    unsigned long base_cnt3[WATCH_CH][3][3];
    unsigned long fired_n[WATCH_CH][3][3];   /* R1: count at the last record */
    int64_t       cool_until_us[WATCH_CH][3][3];
    int           prev[WATCH_CH];
    int           base_frozen;
    long          blind;                     /* samples refused as degenerate */

    int      prev_sym;
    int      have_prev_sym;

    lz_stream_t lz;
    long     block_len;
    long     blocks_seen;
    double   lz_mean, lz_m2;     /* Welford over per-block rates */
    double   base_lz, base_lz_sd;

    uint8_t  base_seen[WATCH_SYMS];
    long     novel_hits;
    long     novel_window;

    int64_t  t_last_us;
    int64_t  slow_since_us;      /* R2 timer, 0 = not slow */
    int64_t  silent_mark_us;     /* R4 bookkeeping       */

    long     syms;
    long     ev_drop;
    int      ev_head, ev_tail;
    watch_ev_t ev[WATCH_EV_RING];
} watch_t;

void watch_init(watch_t *w, long nmax, long block_len);
void watch_free(watch_t *w);

/* The same, with the rule timing supplied per instance.  watch_init() is this
 * with watch_cfg_defaults(), so the M1 numbers are bit-for-bit reproducible. */
void watch_cfg_defaults(watch_cfg_t *c);

/* A preset for a source that emits ~10 Hz -- BLE advertisements, Wi-Fi beacons
 * from one device, a phone's presence, rather than a 10^3 frames/s radio.
 *
 * The numbers are the defaults divided by the rate ratio, rounded to something
 * a human can defend:
 *   block  2048 symbols -> 50   (5 s; R2 keeps its "a few seconds" meaning)
 *   novel  1024         -> 1024 (kept: at 10 Hz a 1024-symbol window is 102 s,
 *                                and R3 should not average over minutes)
 *   nmax   2^18 samples -> 300  (30 s of forgetting, per tri_quant.h's rule of
 *                                thumb: rate x the window you will average over)
 *   hold   10 s         -> 30 s (R2 may only speak after 6 blocks of evidence)
 *   silent 30 s         -> 600 s (a phone that sits still is not a dead radio;
 *                                10 min is the shortest window that does not
 *                                turn "in the room, idle" into an alarm)
 *   cool   60 s         -> 300 s (R1 on a 10 Hz source has 1/1000 of the frames
 *                                to spend; suppress harder, count the repeats)
 *   min_evid 30         -> 30    (3 s of a 10 Hz source: still a quarter of the
 *                                design's 0.25 s at 10^3 -- deliberately kept)
 */
void watch_cfg_radio_10hz(watch_cfg_t *c);
void watch_init_cfg(watch_t *w, const watch_cfg_t *c);

/* Values in: quantise, then behave exactly like watch_symbol(). */
void watch_sample(watch_t *w, float x, float y, float z, int64_t t_us);

/* Trits in.  Used by the rule tests, which must not depend on the quantiser. */
void watch_symbol(watch_t *w, int a, int b, int d, int64_t t_us);

/* Decimate the quantisers' adaptation (triq_set_adapt): every sample is still
 * classified, but the thresholds are only recomputed every Nth.  0 or 1 keeps
 * the exact estimator.  Call right after watch_init(). */
void watch_set_adapt(watch_t *w, uint16_t every);

/* Diagnostic only: per-region cycle totals, accumulated when the translation
 * unit is built with -DWATCH_PROFILE.  The bench status line divides them by
 * the symbol count to get cycles per region per sample; no rule reads them, and
 * without the macro they cost nothing at all. */
#ifdef WATCH_PROFILE
extern uint32_t watch_prof[8];
#endif

/* Freeze the current counts as the baseline.  Call once the warm-up window has
 * been seen; until then no rule may fire.  Returns 0, or -1 if any channel is
 * degenerate -- a baseline built while blind would certify nothing. */
int  watch_baseline_freeze(watch_t *w);

/* Let time pass without a sample, so R4 can notice silence. */
void watch_idle(watch_t *w, int64_t t_us);

/* Pop one event.  Returns 1 on success, 0 when the ring is empty. */
int  watch_poll(watch_t *w, watch_ev_t *ev);

long watch_syms(const watch_t *w);
long watch_ev_drops(const watch_t *w);
double watch_lz_rate(const watch_t *w);
uint32_t watch_sym_count(const watch_t *w, int sym);

/* Read-only views of the counters the rules act on.  The ledger records are
 * filled from these, so the host can reconstruct why an event fired without
 * re-deriving anything; the rules themselves must never read them back -- a
 * getter that fed a verdict would be a second implementation of the rule. */
double  watch_novel_ratio(const watch_t *w);  /* novel_hits/novel_window; 0 if the window is empty */
uint8_t watch_deg_ratio(const watch_t *w);    /* blind/syms * 255; 0 before the first sample */
