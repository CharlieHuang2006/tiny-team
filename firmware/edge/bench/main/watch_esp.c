/*
 * watch_esp -- see watch_esp.h.
 *
 * Nothing here decides anything: it moves samples across the ring, keeps time,
 * and prints.  The rules live in main/watch.c, which is platform-free and is
 * tested on the host (bench/tools/test_watch.c) before it ever runs here.
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "esp_timer.h"
#include "esp_cpu.h"
#include "sdkconfig.h"

#include "watch_esp.h"

#include "tri_quant.h"
#include "watch.h"

#if CONFIG_BENCH_USBMEM
#include "usb_mem.h"      /* ledger_evnt_t, usb_mem_event: the stick is a second sink */
#endif

/* One stream, not two.  M1 asks whether two observers see the same code in the
 * same trajectory, and one trajectory answers that; engine R is the open-loop
 * control and adds a second perturbation for no extra claim.  The watcher
 * preempts engine L (it must: the engines never block), so every ring here is
 * paid for in engine L's symbols/s.  Raise this to 2 only if the cost has been
 * measured again. */
#define WATCH_ENG     1
/* Ring depth.  4096 slots = 48 KB of internal RAM for one engine, and the size
 * is set by the UART, not by the scheduler: the W line is ~150 characters at
 * 115200 baud, so printing it blocks this task for ~13 ms, during which the
 * engine produces ~1750 samples at 135 k symbols/s.  At 2048 slots that left
 * no margin and the ring overflowed a few hundred samples per report -- a
 * measured 0.65 % trickle of drop with everything else healthy.  4096 rides out
 * two prints' worth.  (Do not shrink this without shortening the W line.) */
#define RING_LEN      4096                 /* power of two */
#define RING_MASK     (RING_LEN - 1)
#define BLOCK_LEN     2048                 /* 4096 slots -> 32 KB, internal RAM */

/* Forgetting horizon.  It is a time, not a count: the counter only advances on
 * an adaptation tick, so the wall-clock memory is nmax * WATCH_ADAPT samples =
 * 2^18 * 8 = 2.1 M samples, about 29 s at the engines' ~72 k symbols/s on this
 * build.  Long enough for a stationary Lorenz stream, short enough to follow a
 * drift.  (Before decimation the same 29 s was nmax = 2^20 at 36 k/s.)  The
 * radio lane will need a much smaller number -- see tri_quant.h. */
#define WATCH_NMAX    (1L << 18)

/* Decimation of the quantisers' adaptation -- not of the classification.
 *
 * Measured on the board (esp_cpu_get_cycle_count around watch_sample, -O2): a
 * sample cost 2320 cycles, and 1930 of them -- 82 % -- were the three P2
 * parabolic steps inside triq_push (334 instructions of hardware float each;
 * that is the estimator, not a defect).  The parabolic step only has to track
 * the thresholds' slow drift, so recomputing it every sample is waste: at D=8
 * the trit stream agrees with the exact estimator on 99.76/99.76/99.86 % of
 * samples (host T8 x/y/z) while 7/8 of that cost disappears -- and the bins and
 * the agreement with the board cut do not move (33.8/33.3/32.9 % and
 * 98.34/98.24/99.59 % against the exact estimator's 98.32/98.20/99.80 %).
 * Every sample is still classified, so the stream keeps its adjacency and R1
 * keeps its timing resolution -- exactly what decimating the *samples* would
 * destroy.
 *
 * D=8, not 16: at D=16 the divergence jumps to 1.6-1.9 % and the bins drift to
 * 31.6/34.4 %, and R1 counts transitions.  The remaining 3 % of speed is not
 * worth it. */
#define WATCH_ADAPT   8

#define WARM_US       (20LL * 1000000LL)   /* baseline window */
#define REPORT_US     (5LL * 1000000LL)    /* UART cadence     */
#define POLL_MS       20

typedef struct {
    float             v[RING_LEN][3];
    volatile uint32_t head;               /* producer only */
    volatile uint32_t tail;               /* consumer only */
    volatile uint32_t drop;
} wring_t;

static wring_t   s_ring[WATCH_ENG];
static watch_t   s_watch[WATCH_ENG];
static int64_t   s_frozen_at[WATCH_ENG];
static uint32_t  s_cyc[WATCH_ENG];        /* cycles spent in watch_sample */
static uint32_t  s_cycn[WATCH_ENG];       /* samples measured             */
#ifdef WATCH_PROFILE
static uint32_t  s_prof[8];               /* last report's watch_prof[]   */
#endif
static int       s_started;
static char      s_unit = '?';             /* watch_esp_set_unit() writes it */

void watch_esp_set_unit(char u)
{
    s_unit = u;
}

void watch_esp_push(int eng, float x, float y, float z)
{
    if ((unsigned)eng >= (unsigned)WATCH_ENG) {
        return;
    }
    wring_t *r = &s_ring[eng];
    const uint32_t h = r->head;

    if ((uint32_t)(h - r->tail) >= RING_LEN) {
        r->drop++;                       /* counted, never waited on */
        return;
    }
    r->v[h & RING_MASK][0] = x;
    r->v[h & RING_MASK][1] = y;
    r->v[h & RING_MASK][2] = z;
    r->head = h + 1;
}

long watch_esp_ring_drops(int eng)
{
    if ((unsigned)eng >= (unsigned)WATCH_ENG) {
        return 0;
    }
    return (long)s_ring[eng].drop;
}

static double h1_bits(const uint32_t *h, int n)
{
    double tot = 0.0, hh = 0.0;

    for (int i = 0; i < n; i++) tot += (double)h[i];
    if (tot <= 0.0) return 0.0;
    for (int i = 0; i < n; i++) {
        if (h[i] == 0) continue;
        const double p = (double)h[i] / tot;
        hh -= p * (log(p) / log(2.0));
    }
    return hh;
}

#if CONFIG_BENCH_USBMEM
/* The window the metrics are measured over.  It is the report interval the
 * watcher actually uses, not the cooldown: a copy of the number the console
 * showed is only evidence if both were computed over the same span. */
#define EVNT_WINDOW_MS  5000

/* Knowledge entries, refreshed at most every five seconds.  Suppression is the
 * only thing an entry may do: the record is still written, with every metric
 * intact, but kind becomes LK_KSUPPRESS and sev drops to 0 -- a swallowed event
 * must stay reviewable, otherwise the knowledge base can never be re-examined.
 *
 * The refresh is time-based rather than mount-driven because nothing here may
 * block or wait for the stick: a missing stick must cost a memcpy, not a cell. */
#define KNWL_CACHE       8
#define KNWL_REFRESH_US  (5LL * 1000000LL)

static ledger_knwl_t s_knwl[KNWL_CACHE];
static int           s_nknwl;
static int           s_knwl_loaded;
static int           s_knwl_said;
static int64_t       s_knwl_refresh_us;

static int knwl_hit(const ledger_evnt_t *e, int64_t now_us)
{
    if (!s_knwl_loaded || now_us - s_knwl_refresh_us >= KNWL_REFRESH_US) {
        s_knwl_loaded     = 1;
        s_knwl_refresh_us = now_us;
        s_nknwl           = usb_mem_knwl_read(s_knwl, KNWL_CACHE);

        /* This board has no wall clock, so expiry cannot be enforced.  Saying so
         * once is a requirement, not a nicety: silently treating "unknown" as
         * "not expired" is how a knowledge base starts hiding real alarms. */
        if (s_nknwl > 0 && !s_knwl_said) {
            s_knwl_said = 1;
            printf("knwl: %d entries, no clock, expiry NOT enforced\n", s_nknwl);
        }
    }

    for (int i = 0; i < s_nknwl; i++) {
        if (ledger_knwl_ok(&s_knwl[i], 0, 0) == LEDGER_KNWL_INVALID) {
            continue;               /* a corrupt entry may not suppress anything */
        }
        if (ledger_knwl_match(&s_knwl[i], e->kind, e->rule, e->deg)) {
            printf("knwl suppressed: rule=%d src=%s\n",
                   (int)e->rule, s_knwl[i].source);
            return 1;
        }
    }
    return 0;
}

/* One E line, one record.  Nothing is decided here -- the record is a copy of
 * what the rule already said, which is why an emission failure is ignored: the
 * verdict is in the log above it and in the rules' own counters. */
static void emit_ev(const watch_ev_t *ev, const watch_t *w, int64_t now_us)
{
    ledger_evnt_t e;

    memset(&e, 0, sizeof(e));
    e.unit      = (uint8_t)s_unit;
    /* An unknown rule would silently land on LK_R1 below, so it is kept out. */
    e.rule      = (ev->rule >= WATCH_R_FORBID && ev->rule <= WATCH_R_SILENT)
                  ? (uint8_t)ev->rule : 0;
    e.kind      = (uint8_t)(ev->rule - 1);          /* R1..R4 -> LK_R1..LK_R4 */
    e.flags     = (ev->repeats > 0) ? LF_MERGED : 0x0000;
    e.uptime_us = (uint64_t)now_us;
    e.window_ms = EVNT_WINDOW_MS;
    e.metric_a  = (float)watch_lz_rate(w);
    e.metric_b  = (float)watch_novel_ratio(w);
    e.metric_c  = (float)h1_bits(w->h1, WATCH_SYMS);
    e.thresh[0] = (float)ev->ma;
    e.thresh[1] = (float)ev->mb;
    e.thresh[2] = (float)ev->n;
    e.deg       = watch_deg_ratio(w);
    e.lz_dfn    = 0;
    e.sev       = 1;

    /* An entry may swallow the event, never explain it: kind and sev change,
     * rule/metrics/thresh do not, so the record still says what happened and
     * the host can audit the decision that suppressed it. */
    if (knwl_hit(&e, now_us)) {
        e.kind = LK_KSUPPRESS;
        e.sev  = 0;
    }

    /* Non-blocking: the queue owns the record from here.  A full or missing
     * stick must never change what the watcher does next. */
    usb_mem_event(&e);
}
#endif

static void report_events(int eng, int64_t now, const watch_t *w)
{
    watch_ev_t ev;

#if !CONFIG_BENCH_USBMEM
    (void)w;                      /* the console is the only sink in this build */
#endif

    while (watch_poll(&s_watch[eng], &ev)) {
        switch (ev.rule) {
        case WATCH_R_FORBID:
            printf("E %lld eng=%d R1 ch=%d %d->%d n=%lu base_row=%.0f repeats=%d\n",
                   (long long)(now / 1000), eng, ev.ch, ev.a, ev.b, ev.n,
                   ev.ma, (int)ev.repeats);
            break;
        case WATCH_R_RATE:
            printf("E %lld eng=%d R2 rate=%.3f floor=%.3f blocks=%lu\n",
                   (long long)(now / 1000), eng, ev.ma, ev.mb, ev.n);
            break;
        case WATCH_R_NOVEL:
            printf("E %lld eng=%d R3 novel=%.3f limit=%.3f n=%lu\n",
                   (long long)(now / 1000), eng, ev.ma, ev.mb, ev.n);
            break;
        case WATCH_R_SILENT:
            printf("E %lld eng=%d R4 silent=%.1f\n",
                   (long long)(now / 1000), eng, ev.ma);
            break;
        default:
            continue;             /* an unknown rule has no record layout either */
        }
#if CONFIG_BENCH_USBMEM
        /* After the printf: the console is the primary evidence, the record is
         * the copy that outlives the power cut, so the stick never delays the
         * line that a human is reading. */
        emit_ev(&ev, w, now);
#endif
    }
}

static void watch_task(void *arg)
{
    (void)arg;

    for (int e = 0; e < WATCH_ENG; e++) {
        watch_init(&s_watch[e], WATCH_NMAX, BLOCK_LEN);
        watch_set_adapt(&s_watch[e], WATCH_ADAPT);
    }
    s_started = 1;

    const int64_t t0 = esp_timer_get_time();
    int64_t last_report = t0;
    int64_t last_try[WATCH_ENG] = { 0 };
    long    last_syms[WATCH_ENG] = { 0 };

    for (;;) {
        const int64_t now = esp_timer_get_time();
        long got = 0;                /* samples drained this poll */

        for (int e = 0; e < WATCH_ENG; e++) {
            wring_t *r = &s_ring[e];
            uint32_t t = r->tail;
            const uint32_t h = r->head;
            const uint32_t n = h - t;

            /* What the observer actually costs, measured rather than inferred.
             * An earlier estimate derived ~3400 cycles/sample from the engine's
             * slowdown alone and that number was never checked; `cps=` settles
             * it.  240 MHz, so cps/240 is microseconds per sample. */
            const uint32_t c0 = esp_cpu_get_cycle_count();

            while (t != h) {
                const float *v = r->v[t & RING_MASK];
                watch_sample(&s_watch[e], v[0], v[1], v[2], now);
                t++;
            }
            s_cyc[e]  += esp_cpu_get_cycle_count() - c0;
            s_cycn[e] += n;
            got       += n;
            r->tail = t;

            /* Nothing arrived this poll: let time pass so R4 can notice a
             * source that stopped rather than a source that changed. */
            if (n == 0) {
                watch_idle(&s_watch[e], now);
            }

            /* A rejected baseline must be retried, because a channel can stop
             * being degenerate once the source moves -- but not every poll:
             * RSSI in whole dBm is degenerate for minutes at a time, and one
             * line per 20 ms would flood the port that carries the evidence.
             * Five seconds is slow enough to be silent, fast enough to catch a
             * source that wakes up. */
            if (!s_watch[e].base_frozen && now - t0 >= WARM_US &&
                (last_try[e] == 0 || now - last_try[e] >= 5LL * 1000000LL)) {
                last_try[e]     = now;
                s_frozen_at[e]  = now;
                const int rc = watch_baseline_freeze(&s_watch[e]);
                printf("W %lld eng=%d baseline rc=%d lz=%.3f sd=%.3f syms=%ld\n",
                       (long long)(now / 1000), e, rc, s_watch[e].base_lz,
                       s_watch[e].base_lz_sd, watch_syms(&s_watch[e]));
            }
            report_events(e, now, &s_watch[e]);
        }

        if (now - last_report >= REPORT_US) {
            const double dts = (double)(now - last_report) / 1e6;
            last_report = now;
            for (int e = 0; e < WATCH_ENG; e++) {
                const watch_t *w = &s_watch[e];
                const long   ns  = watch_syms(w);
                const double sps = (double)(ns - last_syms[e]) / dts;
                const double deg = (ns > 0) ? (double)w->blind / (double)ns : 0.0;
                const double cps = (s_cycn[e] > 0)
                                   ? (double)s_cyc[e] / (double)s_cycn[e] : 0.0;
                const long   dn  = ns - last_syms[e];
                const double dsm = (dn > 0) ? (double)dn : 1.0;

                s_cyc[e]  = 0;
                s_cycn[e] = 0;
                last_syms[e] = ns;
#ifdef WATCH_PROFILE
                /* Pooled across engines; meaningful while WATCH_ENG == 1. */
                printf("W %lld eng=%d syms=%ld sps=%.0f cps=%.0f "
                       "p=%.0f/%.0f/%.0f/%.0f/%.0f/%.0f/%.0f "
                       "h1=%.3f lz=%.3f deg=%.4f "
                       "drop=%lu evdrop=%ld x[%.2f %.2f] y[%.2f %.2f] z[%.2f %.2f]\n",
                       (long long)(now / 1000), e, ns, sps, cps,
                       (double)(watch_prof[0] - s_prof[0]) / dsm,
                       (double)(watch_prof[1] - s_prof[1]) / dsm,
                       (double)(watch_prof[2] - s_prof[2]) / dsm,
                       (double)(watch_prof[3] - s_prof[3]) / dsm,
                       (double)(watch_prof[4] - s_prof[4]) / dsm,
                       (double)(watch_prof[5] - s_prof[5]) / dsm,
                       (double)(watch_prof[6] - s_prof[6]) / dsm,
                       h1_bits(w->h1, WATCH_SYMS), watch_lz_rate(w), deg,
                       (unsigned long)s_ring[e].drop, watch_ev_drops(w),
                       triq_lo(&w->q[0]), triq_hi(&w->q[0]),
                       triq_lo(&w->q[1]), triq_hi(&w->q[1]),
                       triq_lo(&w->q[2]), triq_hi(&w->q[2]));
                for (int i = 0; i < 8; i++) s_prof[i] = watch_prof[i];
#else
                printf("W %lld eng=%d syms=%ld sps=%.0f cps=%.0f h1=%.3f lz=%.3f deg=%.4f "
                       "drop=%lu evdrop=%ld x[%.2f %.2f] y[%.2f %.2f] z[%.2f %.2f]\n",
                       (long long)(now / 1000), e, ns, sps, cps,
                       h1_bits(w->h1, WATCH_SYMS), watch_lz_rate(w), deg,
                       (unsigned long)s_ring[e].drop, watch_ev_drops(w),
                       triq_lo(&w->q[0]), triq_hi(&w->q[0]),
                       triq_lo(&w->q[1]), triq_hi(&w->q[1]),
                       triq_lo(&w->q[2]), triq_hi(&w->q[2]));
#endif
            }
        }

        /* Sleep -- but only while the stream is quiet.
         *
         * POLL_MS is a latency floor for an idle source (a radio at 10^3
         * frames/s must not be sampled 20 ms late), not a duty cycle.  A fixed
         * 20 ms sleep against a 135 k symbols/s engine gives the engine one
         * burst of 2700 samples per period into a 2048-slot ring: measured 68 k
         * observed, 28 k/s dropped.  Once both tasks share the core finely the
         * ceiling is 240 MHz / (794 observer + 1778 engine) = 93.3 k symbols/s;
         * measured 93.2 k. */
        vTaskDelay(pdMS_TO_TICKS(got > 0 ? 1 : POLL_MS));
    }
}

int watch_esp_start(void)
{
    if (s_started) return 0;

    memset(s_ring, 0, sizeof(s_ring));

    /* Priority 7 and core 0: above the engines (6), off the core that carries
     * engine R, so the two heavier lanes never sit in each other's way. */
    if (xTaskCreatePinnedToCore(watch_task, "watch", 4096, NULL, 7, NULL, 0)
        != pdPASS) {
        return -1;
    }
    return 0;
}
