/*
 * watch -- the four rules, and nothing else.
 * See watch.h for what each rule claims and what it refuses to claim.
 */
#include "watch.h"

#include <math.h>
#include <string.h>

/* Region timers.  Six intervals inside the per-sample path, so that "the
 * observer costs 2320 cycles a sample" can become "these 40 do, those 1900
 * do" instead of a guess.  With the macro undefined both expand to nothing. */
#ifdef WATCH_PROFILE
#include "esp_cpu.h"
uint32_t watch_prof[8];
#define P_MARK()  uint32_t _pc = esp_cpu_get_cycle_count()
#define P_ADD(i)  do { const uint32_t _pn = esp_cpu_get_cycle_count(); \
                       watch_prof[(i)] += _pn - _pc; _pc = _pn; } while (0)
#else
#define P_MARK()  do { } while (0)
#define P_ADD(i)  do { } while (0)
#endif

static void push_ev(watch_t *w, const watch_ev_t *ev)
{
    const int next = (w->ev_head + 1) % WATCH_EV_RING;

    if (next == w->ev_tail) {
        w->ev_drop++;          /* counted, never silent */
        return;
    }
    w->ev[w->ev_head] = *ev;
    w->ev_head = next;
}

/* R1.  A transition the baseline never produced, out of a row that the baseline
 * populated well enough to have produced it.  Zero hypotheses, zero parameters:
 * either the generator still visits this pair or it does not.
 *
 * The cooldown exists because one flood would otherwise fill the stick; the
 * count of what was suppressed travels in `repeats`, so nothing is lost, only
 * compressed. */
static void rule_forbidden(watch_t *w, int ch, int p, int c, int64_t t_us)
{
    if (w->base_cnt3[ch][p][c] != 0) return;

    const unsigned long seen = w->cnt3[ch][p][c];
    if (seen <= w->fired_n[ch][p][c]) return;      /* nothing new to say */
    if (t_us < w->cool_until_us[ch][p][c]) return; /* still cooling      */

    unsigned long row = 0;
    for (int j = 0; j < 3; j++) row += w->base_cnt3[ch][p][j];
    if (row < w->min_evid) return;

    watch_ev_t ev;
    memset(&ev, 0, sizeof(ev));
    ev.rule    = WATCH_R_FORBID;
    ev.ch      = ch;
    ev.a       = p;
    ev.b       = c;
    ev.n       = seen;
    ev.ma      = (double)row;                      /* baseline row evidence */
    ev.mb      = (double)seen;                     /* occurrences so far    */
    ev.t_us    = t_us;
    ev.repeats = (int)(seen - w->fired_n[ch][p][c] - 1);
    push_ev(w, &ev);

    w->fired_n[ch][p][c]      = seen;
    w->cool_until_us[ch][p][c] = t_us + w->cool_us;
}

/* R3.  The alphabet itself expands: symbols the baseline never contained start
 * taking up room. */
static void rule_novel(watch_t *w, int64_t t_us)
{
    const double frac = (double)w->novel_hits / (double)w->novel_win;

    if (frac <= WATCH_NOVEL_MAX) return;

    watch_ev_t ev;
    memset(&ev, 0, sizeof(ev));
    ev.rule = WATCH_R_NOVEL;
    ev.ch   = -1;
    ev.a    = ev.b = -1;
    ev.n    = (unsigned long)w->novel_hits;
    ev.ma   = frac;
    ev.mb   = WATCH_NOVEL_MAX;
    ev.t_us = t_us;
    push_ev(w, &ev);
}

/* Per-block bookkeeping.  This runs whether or not any rule is allowed to
 * speak: a blind block still has to be counted, it just cannot be trusted. */
static void block_stats(watch_t *w)
{
    const double r = w->lz.h_last;

    w->blocks_seen++;
    if (w->blocks_seen == 1) {
        w->lz_mean = r;
        w->lz_m2   = 0.0;
    } else {
        const double delta = r - w->lz_mean;
        w->lz_mean += delta / (double)w->blocks_seen;
        w->lz_m2   += delta * (r - w->lz_mean);
    }
}

/* R2.  The phrase rate of the last block fell below the baseline floor for
 * HOLD_US.  Repetition is the signature of a beacon, a tunnel, or a jammer
 * holding the channel: all of them spend fewer new phrases per symbol. */
static void rule_rate(watch_t *w, int64_t t_us)
{
    const double r = w->lz.h_last;

    if (!w->base_frozen || w->blocks_seen < 8) return;

    const double sd    = (w->base_lz_sd > 1e-6) ? w->base_lz_sd : 1e-6;
    const double floor = w->base_lz - WATCH_RATE_SIGMA * sd;

    if (r >= floor) {
        w->slow_since_us = 0;
        return;
    }
    if (w->slow_since_us == 0) w->slow_since_us = t_us;
    if (t_us - w->slow_since_us < w->hold_us) return;

    watch_ev_t ev;
    memset(&ev, 0, sizeof(ev));
    ev.rule = WATCH_R_RATE;
    ev.ch   = -1;
    ev.a    = ev.b = -1;
    ev.n    = (unsigned long)w->blocks_seen;
    ev.ma   = r;
    ev.mb   = floor;
    ev.t_us  = t_us;
    push_ev(w, &ev);

    w->slow_since_us = t_us;    /* one record per HOLD window, not per block */
}

void watch_cfg_defaults(watch_cfg_t *c)
{
    c->nmax      = TRIQ_NMAX;
    c->block_len = 0;
    c->novel_win = WATCH_NOVEL_WIN;
    c->min_evid  = WATCH_MIN_EVID;
    c->cool_us   = WATCH_COOL_US;
    c->hold_us   = WATCH_HOLD_US;
    c->silent_us = WATCH_SILENT_US;
}

void watch_cfg_radio_10hz(watch_cfg_t *c)
{
    watch_cfg_defaults(c);
    c->nmax      = 300;                    /*  30 s of forgetting at 10 Hz   */
    c->block_len = 50;                     /*   5 s of symbols per LZ block  */
    c->novel_win = 1024;                   /* 102 s                          */
    c->hold_us   = 30LL * 1000000LL;       /* six blocks must agree          */
    c->silent_us = 600LL * 1000000LL;      /* ten minutes, not thirty seconds */
    c->cool_us   = 300LL * 1000000LL;
    c->min_evid  = 30;                     /*  3 s                           */
}

void watch_init_cfg(watch_t *w, const watch_cfg_t *c)
{
    memset(w, 0, sizeof(*w));

    w->nmax      = c->nmax;
    w->block_len = (c->block_len > 0) ? c->block_len : 0;

    w->novel_win = (c->novel_win > 0) ? c->novel_win : WATCH_NOVEL_WIN;
    w->min_evid  = c->min_evid;
    w->cool_us   = c->cool_us;
    w->hold_us   = c->hold_us;
    w->silent_us = c->silent_us;

    for (int ch = 0; ch < WATCH_CH; ch++) {
        triq_init_n(&w->q[ch], w->nmax);
        w->prev[ch] = -1;
    }
    w->prev_sym = -1;

    /* Block mode is what makes the stream unbounded: the dictionary is flushed
     * every block_len symbols, so memory is O(block_len) and the stream may run
     * forever.  max_nodes == block_len means the table can never fill inside a
     * block, so `saturated` staying 0 is a checkable property. */
    if (w->block_len > 0 && lz_stream_init(&w->lz, (int)w->block_len) == 0) {
        lz_stream_set_block(&w->lz, (int)w->block_len);
    }
}

/* The M1 signature, kept because two firmwares and four host tests call it and
 * because its output must stay bit-for-bit what the M1 numbers were measured on.
 * It is exactly the default configuration with two arguments overridden. */
void watch_init(watch_t *w, long nmax, long block_len)
{
    watch_cfg_t c;

    watch_cfg_defaults(&c);
    c.nmax      = nmax;
    c.block_len = block_len;
    watch_init_cfg(w, &c);
}

void watch_free(watch_t *w)
{
    lz_stream_free(&w->lz);
}

/* Passed straight through to the quantisers: see triq_set_adapt().  The bench
 * calls this with the value its own measurement justifies; the default (every
 * sample) is the exact estimator the host tests pin down. */
void watch_set_adapt(watch_t *w, uint16_t every)
{
    for (int ch = 0; ch < WATCH_CH; ch++) {
        triq_set_adapt(&w->q[ch], every);
    }
}

/* The one place a symbol enters.  `allow` is what a blind sample switches off:
 * a trit that came out of a collapsed quantiser is not evidence, so it may
 * update the counts (the stream must keep flowing) but must never raise a
 * rule. */
static void symbol_raw(watch_t *w, int a, int b, int d, int64_t t_us, int allow)
{
    const int tr[WATCH_CH] = { a, b, d };

    P_MARK();
    for (int ch = 0; ch < WATCH_CH; ch++) {
        const int p = w->prev[ch];
        const int c = tr[ch];

        if (p >= 0) {
            w->cnt3[ch][p][c]++;
            if (allow && w->base_frozen) rule_forbidden(w, ch, p, c, t_us);
        }
        w->prev[ch] = c;
    }
    P_ADD(2);

    const int sym = a * 9 + b * 3 + d;

    w->h1[sym]++;
    if (w->have_prev_sym) w->h2[w->prev_sym * WATCH_SYMS + sym]++;
    w->prev_sym      = sym;
    w->have_prev_sym = 1;
    P_ADD(3);

    if (w->lz.tab != NULL) lz_stream_push(&w->lz, sym);
    P_ADD(4);

    if (w->base_frozen && !w->base_seen[sym]) w->novel_hits++;
    if (++w->novel_window >= w->novel_win) {
        if (allow && w->base_frozen) rule_novel(w, t_us);
        w->novel_window = 0;
        w->novel_hits   = 0;
    }

    w->syms++;
    w->t_last_us = t_us;

    if (w->block_len > 0 && (w->syms % w->block_len) == 0) {
        block_stats(w);
        if (allow) rule_rate(w, t_us);
    }
    P_ADD(5);
}

void watch_symbol(watch_t *w, int a, int b, int d, int64_t t_us)
{
    symbol_raw(w, a, b, d, t_us, 1);
}

void watch_sample(watch_t *w, float x, float y, float z, int64_t t_us)
{
    P_MARK();
    const int a = (int)triq_push(&w->q[0], x);
    const int b = (int)triq_push(&w->q[1], y);
    const int d = (int)triq_push(&w->q[2], z);
    P_ADD(0);

    int blind = 0;
    for (int ch = 0; ch < WATCH_CH; ch++) {
        if (w->q[ch].degenerate) blind = 1;
    }
    if (blind) w->blind++;
    P_ADD(1);

    symbol_raw(w, a, b, d, t_us, !blind);
    P_ADD(6);
}

int watch_baseline_freeze(watch_t *w)
{
    /* A baseline taken while blind certifies nothing, and a baseline taken from
     * too few symbols is noise wearing a uniform. */
    for (int ch = 0; ch < WATCH_CH; ch++) {
        if (w->q[ch].degenerate) return -1;
    }
    if (w->syms < 64) return -1;

    memcpy(w->base_cnt3, w->cnt3, sizeof(w->cnt3));
    memset(w->fired_n, 0, sizeof(w->fired_n));
    memset(w->cool_until_us, 0, sizeof(w->cool_until_us));

    for (int i = 0; i < WATCH_SYMS; i++) {
        w->base_seen[i] = (w->h1[i] != 0) ? 1 : 0;
    }

    w->base_lz = w->lz_mean;
    if (w->blocks_seen > 1) {
        const double n = (double)(w->blocks_seen - 1);
        w->base_lz_sd  = sqrt(w->lz_m2 / n);
    } else {
        w->base_lz_sd = 1.0;   /* nothing observed yet: refuse to be confident */
    }

    w->novel_hits   = 0;
    w->novel_window = 0;
    w->slow_since_us = 0;
    w->silent_mark_us = 0;
    w->base_frozen  = 1;
    return 0;
}

void watch_idle(watch_t *w, int64_t t_us)
{
    if (!w->base_frozen || w->t_last_us == 0) return;
    if (t_us - w->t_last_us < w->silent_us) return;
    if (w->silent_mark_us != 0 && t_us - w->silent_mark_us < w->silent_us) {
        return;
    }

    watch_ev_t ev;
    memset(&ev, 0, sizeof(ev));
    ev.rule = WATCH_R_SILENT;
    ev.ch   = -1;
    ev.a    = ev.b = -1;
    ev.ma   = (double)(t_us - w->t_last_us) / 1e6;   /* seconds of silence */
    ev.t_us = t_us;
    push_ev(w, &ev);

    w->silent_mark_us = t_us;
}

int watch_poll(watch_t *w, watch_ev_t *ev)
{
    if (w->ev_tail == w->ev_head) return 0;
    *ev = w->ev[w->ev_tail];
    w->ev_tail = (w->ev_tail + 1) % WATCH_EV_RING;
    return 1;
}

long watch_syms(const watch_t *w)
{
    return w->syms;
}

long watch_ev_drops(const watch_t *w)
{
    return w->ev_drop;
}

double watch_lz_rate(const watch_t *w)
{
    return w->lz.h_ema;
}

uint32_t watch_sym_count(const watch_t *w, int sym)
{
    if (sym < 0 || sym >= WATCH_SYMS) return 0;
    return w->h1[sym];
}

double watch_novel_ratio(const watch_t *w)
{
    /* An empty window is "no evidence", not "no novelty": returning 1.0 would
     * turn the first poll after boot into a rule firing. */
    return (w->novel_window > 0) ? (double)w->novel_hits / (double)w->novel_window
                                 : 0.0;
}

uint8_t watch_deg_ratio(const watch_t *w)
{
    if (w->syms <= 0) {
        return 0;          /* blind may be stale from an earlier cell */
    }

    const long d = (w->blind * 255) / w->syms;

    /* blind can exceed syms for one sample: the increment and the count are not
     * atomic.  Saturating keeps that from wrapping to a small number, which
     * would read as "almost nothing was refused". */
    return (uint8_t)(d > 255 ? 255 : d);
}

