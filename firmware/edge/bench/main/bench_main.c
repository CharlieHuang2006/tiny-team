/*
 * chaos-run -- two independent symbolic-dynamics engines on one ESP32-S3.
 *
 * Layout
 *   core 0 : engine A, trajectory from (1, 1, 1)
 *   core 1 : engine B, trajectory from (1, 1, 1.01)
 *   main   : report once per second to UART and to a 128x64 SSD1306
 *
 * Each engine owns its own flow state, its own LZ78 dictionary and its own
 * histograms.  There is no queue and no sharing, so this is genuine 2x rather
 * than the isolation-only split tried earlier (where the analyser still fought
 * the integrator for the PSRAM bus).
 *
 * The two trajectories start 0.01 apart in z.  Lyapunov says they separate
 * exponentially, so after a few seconds they are independent samples of the
 * same attractor -- two witnesses instead of one.
 *
 * LZ78 runs in block mode: the dictionary is flushed every BLOCK_LEN symbols,
 * so memory is O(BLOCK_LEN) and the stream may run forever.  The per-block
 * estimates are averaged; a cold start at each boundary biases them slightly
 * high, but unlike the grow-only dictionary the number never drifts low from
 * saturation.
 *
 * Closed-loop experiment
 * ----------------------
 * The pipeline above is open: symbols are produced and counted, and the
 * counts go nowhere.  This file also runs the smallest honest closure of the
 * loop -- the ternary description feeds back into the slicing that made it.
 * Engine L closes the loop; engine R stays open and is the control.  The flow
 * itself is never perturbed, so what is measured is only whether
 * description -> slicing has a fixed point, and how wide that fixed point is.
 *
 * v1 swept the gain g and found a unique fixed point that matches the 33rd and
 * 67th percentiles of each coordinate to within 0.08 -- but its width was
 * exactly zero at g = 0 and grew like g^0.65, i.e. the width was the sampling
 * noise of 2048 correlated symbols amplified by the gain, not a property of the
 * flow.  The loop had no filter: it reacted to every block-to-block wobble.
 *
 * v2 adds the missing organ: a first-order low-pass on the six errors, time
 * constant T blocks.  g is held fixed, so any change in width is attributable
 * to T alone.  Three predictions were staked out before the run:
 *   P1  diam ~ 1/sqrt(T)          -> the width is observation noise
 *   P2  fixed point does not move -> the filter is unbiased
 *   P3  diam keeps shrinking      -> "the range of the event" is a property of
 *                                    the observation window, not of the system
 *
 * Result: P2 holds, P1 and P3 fail, and they had to.  Writing the loop as
 * filter + integrator and linearising around the fixed point, Var(e) gains a
 * factor alpha/(2-alpha) from the filter and the relaxation rate L loses a
 * factor alpha, so the two cancel exactly:
 *
 *     Var(cut) = 4 g sigma^2 / pdf        (no alpha anywhere)
 *     tau_loop = 2 T / (8 g pdf)          (alpha = 1/T, so latency scales with T)
 *     zeta     = 1 / (2 sqrt(8 g pdf T))  (T > ~64 goes underdamped and rings)
 *
 * The eye is a pure reparameterisation of time: same width, T times the wait.
 * Measured on the host over 60000 blocks per T, sd(cut) = 0.1265 / 0.1263 /
 * 0.1314 / 0.1453 for T = 1 / 8 / 64 / 512 -- flat, then up 15% from ringing.
 *
 * Persistence
 * -----------
 * There is no shutdown here.  The operator pulls power, or opening the console
 * toggles DTR and resets the chip.  Both look identical to the firmware, so
 * "save on exit" cannot exist; the record is committed at every phase boundary
 * and an interrupted phase simply runs again.  cursor holds the index of the
 * phase that is running, so a reset during phase k leaves cursor == k and boot
 * resumes at k instead of replaying 0..k-1 (which is what used to happen, and
 * cost up to 340 s per monitor open).  cursor == nphase means the run finished;
 * the next reset then starts a fresh run, after printing the finished one.
 *
 * NVS is copy-on-write behind a journal, so a blob write torn by a power cut
 * leaves the previous record intact rather than half of the new one -- which is
 * why the whole record goes in one blob with a CRC rather than as loose keys.
 *
 * The apparent narrowing on the board at T=512 (diam 0.42 -> 0.23) is a
 * windowing trap, the same one that produced the bogus 1.087 bit/symbol: the
 * histogram ring spans 512 blocks while the loop's correlation time is 100*T
 * blocks, so a range measured inside a window shorter than the correlation
 * time always shrinks.  The host reproduces the board's 0.2250 exactly (0.1909)
 * when both are read through the same 512-block window.
 */
#include <stdio.h>
#include <string.h>
#include <stddef.h>
#include <stdint.h>
#include <math.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "esp_chip_info.h"
#include "esp_mac.h"
#include "esp_rom_crc.h"
#include "nvs.h"
#include "nvs_flash.h"

#include "chaos.h"
#include "ternary.h"
#include "oled.h"

#if CONFIG_BENCH_COUPLE
/* The two-unit experiment.  couple.c is platform-free and proved on the host
 * (bench/tools/test_couple.c); couple_link.c is the UART1 wire between boards;
 * couple_frame.c is the CRC-protected 16-byte format on that wire. */
#include "couple.h"
#include "couple_link.h"
#endif

#if CONFIG_BENCH_USBMEM
#include "usb_mem.h"
#endif

#if CONFIG_BENCH_BB
#include "freertos/queue.h"
#include "bb_rec.h"
#include "bb_store.h"
/* S2-07: the final-judgement frame a coordinator sends after it paired the two
 * judges.  Parsed and stored by the black-box task, which is the only writer. */
#include "judge_final.h"
/* S2-10: the paired A/B result for one case, and its receipt.  Same owner. */
#include "mt_final.h"
#endif

#if CONFIG_BENCH_JUDGE
#include "judge.h"
#endif

/* S2-09: the MicroPython task lane lives in the s2_mpy_embed component, which
 * only the build-s2-mpy-* builds add (EXTRA_COMPONENT_DIRS).  Weak references
 * keep every other build linking unchanged: when the component is absent the
 * symbols stay NULL and nothing is called.  The component is linked whole
 * (WHOLE_ARCHIVE), so the definitions are present when it is there -- a weak
 * reference alone would not pull an archive member. */
typedef void (*s2_emit_fn)(const char *line, int len);
extern void s2_task_set_emit(s2_emit_fn fn) __attribute__((weak));
extern int  s2_task_start(void) __attribute__((weak));
extern int  s2_task_feed(const char *line, int len) __attribute__((weak));

#if CONFIG_BENCH_WATCH
#include "watch_esp.h"
#endif

#if CONFIG_BENCH_MESH
/* The wireless mini-team lane: ESP-MESH child + TinyML over the ternary stream.
 * mesh.c is platform-glue (Wi-Fi + ESP-MESH), tinyml.c is a 4-parameter
 * perceptron.  Neither touches the ternary core. */
#include "mesh.h"
#include "tinyml.h"
/* coded_op is the platform-free compute the harness task calls; the same file
 * is compiled by the Mac host tests, so the board and the tests share one
 * implementation. */
#include "coded_op.h"
#endif

static const char *TAG = "run";

#define STRIDE      5        /* integration steps per emitted symbol        */
#define BLOCK_LEN   131072   /* LZ78 block: 2 MB dictionary per engine      */
#define OLED_SCL    18       /* measured: 0x3C answers on 18/17, not 17/18 */
#define OLED_SDA    17

#define FB_BLOCK    2048     /* symbols per control step of the closed loop   */
#define FB_HIST     512      /* control snapshots kept for the width measure  */

/* The slicing partition: two boundaries per coordinate, six numbers total.
 * In open-loop mode these are the constants that used to sit inline in
 * engine_task(); in closed-loop mode they are the only thing the feedback is
 * allowed to move. */
typedef struct {
    float xlo, xhi;
    float ylo, yhi;
    float zlo, zhi;
} cut_t;

typedef struct {
    float g;             /* feedback gain; 0 keeps the loop open            */
    int   T;             /* third-eye time constant, in control blocks      */
    int   secs;          /* how long this phase runs                        */
} phase_t;

/* v2: the only thing that changes across these phases is how long the eye
 * integrates before it believes what it sees.  g is held at the v1 value that
 * converged, so any change in the width has to come from T alone. */
static const phase_t PHASES[] = {
    { 0.05f,   1,  40 },   /* v1 condition: T = 1, no filter at all      */
    { 0.05f,   8, 100 },
    { 0.05f,  64, 100 },
    { 0.05f, 512, 100 },   /* ~1.05M symbols per decision                */
};
static const int PHASE_N = (int)(sizeof(PHASES) / sizeof(PHASES[0]));

/* ------------------------------------------------------------------ */
/* persistence: the record that survives a power cut                   */
/* ------------------------------------------------------------------ */
#define NVS_NS     "chaos"
#define NVS_KEY    "run_record"
#define REC_MAGIC  0x534f4843u      /* "CHOS" */
#define REC_VER    1u
#define REC_PHMAX  8

typedef struct {
    float    g;
    int32_t  T;
    float    diam, drift, errf, err;
    float    cut[6];
    float    h_closed, h_open;
    uint32_t steps;
    uint8_t  clamped;
    uint8_t  valid;
    uint8_t  pad[2];
} ph_rec_t;

typedef struct {
    uint32_t magic;
    uint16_t ver;
    uint16_t nphase;    /* PHASE_N of the firmware that wrote this        */
    uint16_t cursor;    /* phase running now; == nphase when the run ends */
    uint16_t runs;      /* completed runs so far                          */
    uint32_t boots;     /* power-ons seen, including this one             */
    ph_rec_t ph[REC_PHMAX];
    uint32_t crc;
} rec_t;

/* Zero-initialised static, and every save only writes fields, so the padding
 * bytes are always zero and the CRC over the struct is reproducible. */
static rec_t g_rec;

_Static_assert(sizeof(PHASES) / sizeof(PHASES[0]) <= REC_PHMAX,
               "PHASES[] does not fit in rec_t");

static void rec_seal(rec_t *r)
{
    r->magic = REC_MAGIC;
    r->ver   = REC_VER;
    r->crc   = esp_rom_crc32_le(0, (const uint8_t *)r, (uint32_t)offsetof(rec_t, crc));
}

/* Returns 1 only for a record that is intact, same version, same phase count.
 * Anything else is treated as "no record": a half-written or stale blob must
 * never be resumed into. */
static int rec_load(rec_t *r)
{
    nvs_handle_t h;
    size_t       n  = sizeof(*r);
    int          ok = 0;

    memset(r, 0, sizeof(*r));
    if (nvs_open(NVS_NS, NVS_READONLY, &h) != ESP_OK) {
        return 0;
    }
    if (nvs_get_blob(h, NVS_KEY, r, &n) == ESP_OK && n == sizeof(*r) &&
        r->magic == REC_MAGIC && r->ver == REC_VER &&
        esp_rom_crc32_le(0, (const uint8_t *)r, (uint32_t)offsetof(rec_t, crc)) == r->crc) {
        ok = 1;
    }
    nvs_close(h);
    return ok;
}

static int rec_save(rec_t *r)
{
    nvs_handle_t h;
    esp_err_t    err;

    rec_seal(r);
    err = nvs_open(NVS_NS, NVS_READWRITE, &h);
    if (err == ESP_OK) {
        err = nvs_set_blob(h, NVS_KEY, r, sizeof(*r));
        if (err == ESP_OK) {
            err = nvs_commit(h);
        }
        nvs_close(h);
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "nvs save failed: %s", esp_err_to_name(err));
        return -1;
    }
    return 0;
}

static void rec_dump(const rec_t *r, const char *why)
{
    ESP_LOGW(TAG, "--- record %s: complete runs %u, boots %u, stopped at phase %u/%u ---",
             why, (unsigned)r->runs, (unsigned)r->boots,
             (unsigned)r->cursor, (unsigned)r->nphase);

    for (int i = 0; i < REC_PHMAX && i < (int)r->nphase; i++) {
        const ph_rec_t *p = &r->ph[i];

        if (!p->valid) {
            continue;
        }
        ESP_LOGW(TAG, "  ph%d  g=%.2f T=%-3d diam %7.4f drift %7.4f err %.4f errf %.4f %s",
                 i, (double)p->g, (int)p->T, (double)p->diam, (double)p->drift,
                 (double)p->err, (double)p->errf, p->clamped ? "CLAMPED" : "");
        ESP_LOGW(TAG, "       x[%6.2f %6.2f] y[%6.2f %6.2f] z[%6.2f %6.2f]  h %.4f/%.4f",
                 (double)p->cut[0], (double)p->cut[1], (double)p->cut[2],
                 (double)p->cut[3], (double)p->cut[4], (double)p->cut[5],
                 (double)p->h_closed, (double)p->h_open);
    }
}

typedef struct {
    char        id;
    float       x0, y0, z0;
    int         core;

    lz_stream_t lz;
    uint32_t    h1cnt[27];
    uint32_t    h2cnt[27 * 27];
    uint8_t     prev;
    int         have;

    volatile uint32_t steps;
    volatile uint32_t syms;

    /* published by the reporter */
    double rate_steps;
    double rate_syms;
    double h1;
    double h2h1;
    double hlz;

    /* ---- closed loop ---- */
    cut_t            cut;                 /* the slicing, now a variable */
    volatile float   g;                   /* written by the reporter     */
    volatile float   alpha;               /* 1/T, the eye's bandwidth    */
    float            last_alpha;
    float            ef[6];               /* filtered occupancy error    */

    uint32_t         occ[3][3];           /* [coordinate][bin], per block */
    uint32_t         occ_tot;
    uint32_t         fb_blocks;

    float            hist[FB_HIST][8];    /* 0..5 cut, 6 |ef|, 7 raw err  */
    volatile uint32_t hist_n;
    volatile int     clamped;             /* cut hit a limit at least once */
    volatile int     reset_gen;           /* bumped to reseed the integrator */
} engine_t;

static engine_t  eng[2];

#if CONFIG_BENCH_COUPLE
/*
 * Two units, one flow.
 *
 * Only engine L is coupled.  R keeps running open-loop on both boards, so a
 * coupled run still contains its own control arm on the same silicon at the
 * same time -- if the coupling is what merges the trajectories, R must NOT
 * merge, and that comparison costs nothing.
 *
 * s_self is published by the engine task purely so the reporter can print the
 * inter-board residual.  It is not used in the dynamics: the coupling reads
 * s_link.peer, which only clink_poll() writes.
 */
static clink_t        s_link;
static float          s_couple_g;
static volatile float s_self[3];
#endif

/* Since M2a nothing sets this back to 0: a finished run opens the next one, and
 * the only way to stop the sweep is to cut the power.  It stays a flag rather
 * than a constant so `while (running)` in engine_task keeps reading a variable
 * the compiler cannot hoist -- and so a future `STOP` command has one place to
 * write, instead of having to reintroduce a control path through the loop. */
static volatile int running = 1;

#if CONFIG_BENCH_MESH
/* Wireless mini-team: a 4-parameter perceptron over the ternary stream.  It is
 * only ever touched from the reporter loop (priority 7), so it shares nothing
 * with the engines. */
static tinyml_t g_tm;

/* Answer one `cc` compute shard.  The wire format is the one the host tests
 * pin down (测试/协议.md): short keys, because the child's mesh frame and the
 * coordinator's 128 B line are both tighter than a cJSON field name.
 *
 *   {"t":"cc","i":<id>,"o":"mv"|"crc","r":<shard>, ...}
 *
 * Every answer is derived from the request alone, so a wrong number cannot be
 * excused as a stale cache: it is either a bug in coded_op or a broken link. */
static void handle_cc_task(const char *task)
{
    co_req_t req;
    char     rep[192];
    int      rn;

    co_parse(task, &req);
    if (req.delay_ms > 0) {
        vTaskDelay(pdMS_TO_TICKS(req.delay_ms));   /* slow board, on purpose */
    }
    if (req.drop) {
        return;                                    /* silence is a fault too */
    }
    rn = co_run(&req, rep, sizeof(rep));
    if (rn > 0) {
        mesh_broadcast(rep, rn);
    }
}

/* Handle one harness task from the coordinator (a single NDJSON line already
 * null-terminated).  This is the MVP harness: recognise task_type by substring
 * (no cJSON on the S3), run the matching local action, and answer with one
 * result JSON.  Unknown types are rejected, not guessed (schema P2). */
static void handle_mesh_task(const char *task, const float *feat, float ml, char unit)
{
    const char *actor = (unit == 'A') ? "edge-coding" : "edge-debugging";
    char        out[160];
    int         mlen;

    if (strstr(task, "\"t\":\"cc\"")) {
        handle_cc_task(task);
        return;
    }
    if (strstr(task, "team_ping")) {
        mlen = snprintf(out, sizeof(out),
                        "{\"kind\":\"result\",\"status\":\"ok\",\"task_type\":\"team_ping\","
                        "\"from\":\"%s\",\"to\":\"coordinator\",\"unit\":\"%c\"}",
                        actor, unit);
    } else if (strstr(task, "edge_compute")) {
        /* 10-07 T2: this used to answer with the TinyML output dressed up as
         * the result of whatever op was asked for.  A number that is not the
         * answer is worse than no number, so the capability is now honestly
         * absent (P2: unknown is not a default). */
        mlen = snprintf(out, sizeof(out),
                        "{\"kind\":\"result\",\"status\":\"rejected\",\"task_type\":\"edge_compute\","
                        "\"from\":\"%s\",\"to\":\"coordinator\",\"unit\":\"%c\","
                        "\"error\":{\"code\":\"E_CAP_MISSING\"}}",
                        actor, unit);
    } else if (strstr(task, "query")) {
        mlen = snprintf(out, sizeof(out),
                        "{\"kind\":\"result\",\"status\":\"ok\",\"task_type\":\"query\","
                        "\"from\":\"%s\",\"to\":\"coordinator\",\"unit\":\"%c\","
                        "\"L_steps\":%.0f,\"R_steps\":%.0f}",
                        actor, unit, eng[0].rate_steps, eng[1].rate_steps);
    } else {
        mlen = snprintf(out, sizeof(out),
                        "{\"kind\":\"result\",\"status\":\"rejected\",\"error\":\"E_UNKNOWN_TYPE\","
                        "\"from\":\"%s\",\"to\":\"coordinator\"}",
                        actor);
    }

    if (mlen > 0 && mlen < (int)sizeof(out)) {
        mesh_broadcast(out, mlen);
    }
}

#if CONFIG_BENCH_BB
/* Black-box lane: every BB1| frame is stored on the card, every BBQ| request
 * dumps records back.  A queue keeps a slow FAT write from blocking the mesh
 * RX task -- a dump is hundreds of frames and the ESP-NOW receive queue is
 * short. */
typedef struct {
    uint16_t len;
    char     line[256];
} bb_item_t;

static QueueHandle_t s_bbq;
static bb_asm_t      s_asm;
/* S2-07: the last N reqs that already have a JUDGEFINAL record.  A resent frame
 * (the Mac retries with the same req when a reply is lost) must answer with the
 * record that exists, not write a second one -- "150 judgements, 150 records"
 * would otherwise be a claim about traffic, not about judgements. */
static jf_dedup_t    s_jf_seen;
/* S2-10: the (task, case, run) table behind "a resent solution writes no
 * second record".  Its own table, not S2-07's: a judge req and a solution run
 * are different identities and must never shadow each other. */
static mt_dedup_t    s_mt_seen;

static uint64_t bb_now_ms(void)
{
    return (uint64_t)(esp_timer_get_time() / 1000);
}

static void bb_sink(void *ctx, const bb_meta_t *m, const uint8_t *payload,
                    uint32_t len)
{
    (void)ctx;
    uint32_t dig = bb_payload32(payload, len);
    int      seen = (m->msg_id != 0u) && !bb_store_msg_new(m->msg_id);

    if (seen) {
        int rule = bb_msg_rule(1, bb_store_msg_digest(m->msg_id), dig);

        if (rule == BB_MSG_DUP) {
            char a[48];
            /* Already on the card.  Answer with the seq of the last record
             * written, not with -1: the Mac needs to know where the record is
             * in order to dump it, and an ESP-NOW broadcast (this ack) can be
             * lost once and retried.  The Mac sends messages in order, so for
             * a duplicate msg_id the last written record *is* that message's
             * record.  When the digest is unknown (a record written before the
             * last reboot) the same rule applies -- see bb_msg_rule. */
            long last = (long)bb_store_seq() - 1;
            int w = snprintf(a, sizeof(a), "BBA|%lu|%ld\n",
                             (unsigned long)m->msg_id, last);

            if (w > 0) {
                mesh_broadcast(a, w);
            }
            return;
        }
        if (rule == BB_MSG_CONFLICT) {
            /* S2-11 item 3: the id is on the card already and the content is
             * different.  Writing it would put two records under one id and
             * make the Mac's "read back by id" ambiguous; answering BBA would
             * claim a write that did not happen.  Refuse with its own line so
             * the Mac records 未写, and leave the chain untouched.  The Mac's
             * id source is persisted now, so a reuse is a bug, and the whole
             * point is that it is visible. */
            char a[64];
            int  w = snprintf(a, sizeof(a), "E_DUP_CONFLICT|%lu|%08lx\n",
                              (unsigned long)m->msg_id, (unsigned long)dig);

            ESP_LOGE("bb", "msg id %lu reused with other content; not written",
                     (unsigned long)m->msg_id);
            if (w > 0) {
                mesh_broadcast(a, w);
            }
            return;
        }
    }

    long seq = bb_store_append(m->src, m->kind, m->t_host_ms, payload, len,
                               m->t_board_ms ? m->t_board_ms : bb_now_ms(),
                               m->msg_id);

    if (seq < 0) {
        ESP_LOGE("bb", "append failed (%ld)", seq);
        return;
    }
    if (m->msg_id != 0u) {
        char a[48];
        int w = snprintf(a, sizeof(a), "BBA|%lu|%ld\n",
                         (unsigned long)m->msg_id, seq);

        if (w > 0) {
            mesh_broadcast(a, w);
        }
    }
}

/* Dump pacing.
 *
 * S2-06 measured the dump on the S2-03 build: one request for 8 records (26
 * fragments) delivered 21 of them, and the coordinator's own counter showed
 * rxq_full=6 -- its 16-deep ESP-NOW queue plus a 115200 console that can print
 * about 60 lines/s cannot take a dump emitted at radio speed.  Reading is
 * idempotent, but every lost fragment costs a round trip, so the source paces
 * itself at BB_DUMP_FPS instead.  This is not the forwarding budget: that one
 * (8 frames/s, serial->mesh) stays exactly as it is. */
#define BB_DUMP_FPS      40
static int64_t s_bb_next_emit_us;

static void bb_emit(const char *line, int len, void *ctx)
{
    int64_t gap = 1000000 / BB_DUMP_FPS;
    int64_t now = esp_timer_get_time();

    (void)ctx;
    while ((now = esp_timer_get_time()) < s_bb_next_emit_us) {
        vTaskDelay(1);          /* 1 ms tick on this build */
    }
    s_bb_next_emit_us = now + gap;
    mesh_broadcast(line, len);
}

static int bb_post(const char *line, int len)
{
    bb_item_t it;

    if (s_bbq == NULL || len <= 0 || len >= (int)sizeof(it.line)) {
        return -1;
    }
    it.len = (uint16_t)len;
    memcpy(it.line, line, (size_t)len);
    return (xQueueSend(s_bbq, &it, 0) == pdTRUE) ? 0 : -1;
}

/* S2-05: a verdict the judge produced on this board, to be recorded as
 * source=minireply.  It goes through the same queue as BB1| frames, so the
 * one task that owns bb_store is the only writer -- a second writer would put
 * two records at the same offset. */
void bb_local_line(const char *line, int len)
{
    (void)bb_post(line, len);
}

static void bb_task(void *arg)
{
    (void)arg;
    if (!usb_mem_wait_ready(60000)) {
        ESP_LOGW("bb", "no card within 60 s; the lane waits for one");
    }
    if (bb_store_init(bb_now_ms()) != 0) {
        ESP_LOGE("bb", "store init failed; nothing will be recorded");
    }
    bb_asm_init(&s_asm);
    jf_dedup_init(&s_jf_seen);
    mt_dedup_init(&s_mt_seen);

    for (;;) {
        bb_item_t it;

        if (xQueueReceive(s_bbq, &it, pdMS_TO_TICKS(200)) == pdTRUE) {
            if (strncmp(it.line, "BB1|", 4) == 0) {
                bb_frame_t f;
                uint8_t    chunk[BB_CHUNK];

                if (bb_parse_frame(it.line, it.len, &f, chunk, sizeof(chunk)) != 0) {
                    ESP_LOGW("bb", "rejected frame: %.40s", it.line);
                } else {
                    /* S2-11 item 3: the id alone cannot decide anything.  A
                     * resend of a written message and a *different* message
                     * reusing the id look identical here; only the assembled
                     * payload tells them apart, so every frame goes to the
                     * assembler and bb_sink() decides (write / ack / refuse). */
                    (void)bb_asm_feed(&s_asm, bb_now_ms(), &f, chunk, bb_sink, NULL);
                }
            } else if (strncmp(it.line, "ASR|", 4) == 0 ||
                       strncmp(it.line, "ASM|", 4) == 0) {
                /* S2-05: B's own verdict for one judgement.  The payload is
                 * the reply line exactly as it went uplink, so the card and
                 * the Mac's label compare without a decoder -- and the number
                 * of records is the number of judgements. */
                long seq = bb_store_append(BB_SRC_MINIREPLY, BB_KIND_LINE, 0,
                                           (const uint8_t *)it.line, it.len,
                                           bb_now_ms(), 0);

                if (seq < 0) {
                    ESP_LOGE("bb", "verdict record failed (%ld)", seq);
                }
            } else if (strncmp(it.line, "ASF|", 4) == 0) {
                /* S2-07: the coordinator's paired verdict for one request.
                 * Strict parse, at most one record per req, and always a
                 * receipt -- silence would be indistinguishable from "B is
                 * down", and the Mac would then have to guess bb_seq. */
                jf_rec_t r;

                if (jf_parse_final(it.line, it.len, &r) != 0) {
                    ESP_LOGW("bb", "ASF refused, nothing recorded: %.60s",
                             it.line);
                } else {
                    char pay[192];
                    int  pn = jf_payload(pay, (int)sizeof(pay), &r);
                    long seq = jf_dedup_lookup(&s_jf_seen, r.req);
                    char rc[JF_LINE_MAX + 1];
                    int  rn;

                    if (seq < 0 && pn > 0) {
                        seq = bb_store_append(BB_SRC_JUDGEFINAL, BB_KIND_LINE, 0,
                                              (const uint8_t *)pay, (uint32_t)pn,
                                              bb_now_ms(), 0);
                        if (seq < 0) {
                            ESP_LOGE("bb", "judgefinal record failed (%ld)", seq);
                            seq = -1;
                        } else {
                            jf_dedup_put(&s_jf_seen, r.req, seq);
                            ESP_LOGI("bb", "judgefinal req %lu -> seq %ld",
                                     (unsigned long)r.req, seq);
                        }
                    } else if (seq >= 0) {
                        /* A repeat.  Answer with the record that already
                         * exists: the Mac's retry and its first attempt are
                         * the same judgement, so they must get the same seq. */
                        ESP_LOGI("bb", "judgefinal req %lu already at seq %ld",
                                 (unsigned long)r.req, seq);
                    }
                    rn = jf_build_receipt(rc, (int)sizeof(rc), r.req, seq);
                    if (rn > 0) {
                        mesh_broadcast(rc, rn);
                    }
                }
            } else if (strncmp(it.line, "MTF|", 4) == 0) {
                /* S2-10: the coordinator's paired A/B result for one case.
                 * One record per (task, case, run); the run id is the first 16
                 * hex of the solution's source sha, so a retry of the same
                 * solution writes nothing while a different solution always
                 * does.  Always a receipt: silence would be indistinguishable
                 * from "B is down", and the Mac would have to guess bb_seq
                 * (S2-07's lesson, kept unchanged). */
                mt_rec_t r;
                char     rc[MT_LINE_MAX + 1];
                int      rn;

                if (mt_parse_final(it.line, it.len, &r) != 0) {
                    ESP_LOGW("bb", "MTF refused, nothing recorded: %.60s",
                             it.line);
                } else {
                    char pay[192];
                    int  pn = mt_payload(pay, (int)sizeof(pay), &r);
                    long seq = mt_dedup_lookup(&s_mt_seen, r.task, r.case_id,
                                               r.run, mt_pay32(pay, pn));

                    if (seq < 0 && pn > 0) {
                        seq = bb_store_append(BB_SRC_TASK, BB_KIND_LINE, 0,
                                              (const uint8_t *)pay,
                                              (uint32_t)pn, bb_now_ms(), 0);
                        if (seq < 0) {
                            ESP_LOGE("bb", "MTF record failed (%ld)", seq);
                            seq = -1;
                        } else {
                            mt_dedup_put(&s_mt_seen, r.task, r.case_id, r.run,
                                         mt_pay32(pay, pn), seq);
                            ESP_LOGI("bb", "MTF %lu/%lu %s -> seq %ld",
                                     (unsigned long)r.task,
                                     (unsigned long)r.case_id, r.run, seq);
                        }
                    } else if (seq >= 0) {
                        /* A repeat of the same solution: answer with the
                         * record that already exists, so the Mac's retry and
                         * its first attempt are one row with one bb_seq. */
                        ESP_LOGI("bb", "MTF %lu/%lu %s already at seq %ld",
                                 (unsigned long)r.task,
                                 (unsigned long)r.case_id, r.run, seq);
                    }
                    rn = mt_build_receipt(rc, (int)sizeof(rc), r.task,
                                          r.case_id, r.run, seq);
                    if (rn > 0) {
                        mesh_broadcast(rc, rn);
                    }
                }
            } else if (strncmp(it.line, "BBQ|", 4) == 0) {
                unsigned from = 0, n = 0;

                if (sscanf(it.line, "BBQ|%u|%u", &from, &n) == 2) {
                    if (n == 0) {
                        /* Status only: how far the chain has got.  The Mac uses
                         * this to dump a short tail instead of the whole file,
                         * because every BBD line is a lossy broadcast. */
                        char s[96];
                        int w = snprintf(s, sizeof(s), "BBS|%llu|%u|%llu\n",
                                         (unsigned long long)bb_store_seq(),
                                         0u, 0ull);

                        if (w > 0) {
                            mesh_broadcast(s, w);
                        }
                        continue;
                    }
                    (void)bb_asm_flush(&s_asm, bb_now_ms(), bb_sink, NULL);
                    int64_t t_dump = esp_timer_get_time();
                    int sent = bb_store_dump(from, n, bb_emit, NULL);
                    ESP_LOGI(TAG, "bb: dump from=%u n=%u sent=%d in %lld ms",
                             from, n, sent,
                             (long long)((esp_timer_get_time() - t_dump) / 1000));
                    char s[64];
                    int w = snprintf(s, sizeof(s), "BBX|%u|%d\n", from, sent);

                    if (w > 0) {
                        mesh_broadcast(s, w);
                    }
                }
            }
        }
        (void)bb_asm_tick(&s_asm, bb_now_ms(), bb_sink, NULL);
    }
}
#endif /* CONFIG_BENCH_BB */

/* 常驻 RX 任务。T-10 之前 mesh 队列只在下面 1 s 的 reporter 节拍里被“碰”
 * 一次：每次只取一条就走，剩下的必须等下一秒。串行投递的多个任务因此按
 * 1 s/条排队（T-10 量的就是这个）。现在阻塞等消息，收到就处理，立刻回去等。 */
static void mesh_rx_task(void *arg)
{
    const char unit = (char)(intptr_t)arg;
    char rbuf[256];

    for (;;) {
        int n = mesh_wait_rx(rbuf, sizeof(rbuf) - 1, 100);
        if (n <= 0) {
            continue;
        }
        rbuf[n] = '\0';
#if CONFIG_BENCH_BB
        /* S2-07: a final judgement is written by the black-box task, so it is
         * handed over before the judge's "AS" prefix test -- otherwise B would
         * treat it as an unknown judge frame and drop it, and the chain would
         * never see the answer it is supposed to prove. */
        if (strncmp(rbuf, "ASF|", 4) == 0) {
            if (bb_post(rbuf, n) != 0) {
                ESP_LOGW(TAG, "bb queue full; ASF dropped");
            }
            continue;
        }
        /* S2-10: the paired A/B result is also a black-box record, and it must
         * be handled before the MT* lane below -- s2_task_feed() would try to
         * assemble it as a task frame and drop it, and the chain would never
         * see the result it is meant to prove. */
        if (strncmp(rbuf, "MTF|", 4) == 0) {
            if (bb_post(rbuf, n) != 0) {
                ESP_LOGW(TAG, "bb queue full; MTF dropped");
            }
            continue;
        }
#endif
#if CONFIG_BENCH_JUDGE
        /* S2-05: every AS* line belongs to the judge task, which owns the
         * PSRAM index and the card.  Handing it over here keeps a 1 MB card
         * write from blocking the radio receive queue. */
        if (strncmp(rbuf, "AS", 2) == 0) {
            if (!judge_post(rbuf, n)) {
                ESP_LOGW(TAG, "judge refused: %.24s", rbuf);
            }
            continue;
        }
#endif
        /* S2-09: MT* lines belong to the MicroPython task lane.  The runner
         * assembles the frames and answers MTR/MTB, so this task only hands
         * the line over and goes back to waiting. */
        if (s2_task_feed != NULL && s2_task_feed(rbuf, n)) {
            continue;
        }
#if CONFIG_BENCH_BB
        /* The black-box lane is not a task for either engine: hand the line to
         * the storage task and go straight back to waiting. */
        if (strncmp(rbuf, "BB1|", 4) == 0 || strncmp(rbuf, "BBQ|", 4) == 0) {
            if (strncmp(rbuf, "BBQ|", 4) == 0) {
                ESP_LOGI(TAG, "bb: request arrived at the radio: %s", rbuf);
            }
            if (bb_post(rbuf, n) != 0) {
                ESP_LOGW(TAG, "bb queue full; frame dropped");
            }
            continue;
        }
#endif
        ESP_LOGI(TAG, "mesh task: %s", rbuf);
        /* feat/ml 在这条路上没人用（它们只喂本地 TinyML 训练），给空值即可。 */
        handle_mesh_task(rbuf, NULL, 0.0f, unit);
    }
}
#endif

static double shannon(const uint32_t *cnt, int k)
{
    double tot = 0.0, h = 0.0;

    for (int i = 0; i < k; i++) {
        tot += (double)cnt[i];
    }
    if (tot <= 0.0) {
        return 0.0;
    }
    for (int i = 0; i < k; i++) {
        if (cnt[i] != 0u) {
            double p = (double)cnt[i] / tot;

            h -= p * (log(p) / log(2.0));
        }
    }
    return h;
}

/* ------------------------------------------------------------------ */
/* closed loop: description -> slicing                                 */
/* ------------------------------------------------------------------ */
/*
 * Open loop (what the board did until now): flow -> symbols -> statistics,
 * and the statistics go nowhere.  The partition is six constants.
 *
 * Closed loop: the same statistics come back and move the six constants.
 * The flow is never touched, so what closes is the edge from the ternary
 * description to the slicing that produced it.  That is the smallest honest
 * version of the loop, and it is the one that decides whether the thing has
 * a fixed point at all.
 *
 * Target: every bin holds one third of the samples.  Equal occupancy is the
 * unique fixed point of this law and it is the balanced partition; for the
 * Lorenz x coordinate the middle bin then sits on the lobe-crossing region,
 * which is exactly the symbol C that ternary.h describes.
 *
 * Gain g is the whole experiment:
 *   g too small  the cut never moves      -> loop dead, no fixed point
 *   g critical   the cut settles          -> the settled width is the only
 *                                            measurable candidate for "the
 *                                            range of a 事象"
 *   g too large  the cut rings / clamps   -> self-excited
 */
static float clampf(float v, float lo, float hi)
{
    return (v < lo) ? lo : ((v > hi) ? hi : v);
}

static void loop_step(engine_t *e)
{
    const float g = e->g;
    float      *h = e->hist[e->hist_n % FB_HIST];

    h[6] = 0.0f;
    h[7] = 0.0f;

    if (e->occ_tot > 0u && g > 0.0f) {
        const double t   = (double)e->occ_tot;
        const double fx1 = (double)e->occ[0][0] / t;
        const double fx2 = (double)(e->occ[0][0] + e->occ[0][1]) / t;
        const double fy1 = (double)e->occ[1][0] / t;
        const double fy2 = (double)(e->occ[1][0] + e->occ[1][1]) / t;
        const double fz1 = (double)e->occ[2][0] / t;
        const double fz2 = (double)(e->occ[2][0] + e->occ[2][1]) / t;

        /* Raw error, one per boundary: f1 should be 1/3, f2 should be 2/3. */
        float raw[6];

        raw[0] = (float)(fx1 - 1.0 / 3.0);
        raw[1] = (float)(fx2 - 2.0 / 3.0);
        raw[2] = (float)(fy1 - 1.0 / 3.0);
        raw[3] = (float)(fy2 - 2.0 / 3.0);
        raw[4] = (float)(fz1 - 1.0 / 3.0);
        raw[5] = (float)(fz2 - 2.0 / 3.0);

        /* 第三只眼: low-pass the six errors before believing them.
         *
         * alpha = 1/T.  T = 1 means no eye at all -- that is v1, which chased
         * the block-to-block fluctuation of 2048 correlated symbols and turned
         * it into threshold jitter.  The eye does not remove the fluctuation;
         * the world still wobbles.  It removes the *reaction*, so the cut
         * settles on the long-run quantile instead of the last block's
         * accident.  It is unbiased, so the fixed point must not move with T.
         */
        const float a = e->alpha;
        float       rawmag = 0.0f;

        for (int j = 0; j < 6; j++) {
            if (a != e->last_alpha) {
                e->ef[j] = raw[j];          /* phase change: restart clean */
            } else {
                e->ef[j] = (1.0f - a) * e->ef[j] + a * raw[j];
            }
            rawmag += fabsf(raw[j]);
        }
        e->last_alpha = a;

        /* The 8 / 6 factors are the coordinate's natural half-width, so g
         * stays dimensionless. */
        e->cut.xlo -= g * e->ef[0] * 8.0f;
        e->cut.xhi -= g * e->ef[1] * 8.0f;
        e->cut.ylo -= g * e->ef[2] * 8.0f;
        e->cut.yhi -= g * e->ef[3] * 8.0f;
        e->cut.zlo -= g * e->ef[4] * 6.0f;
        e->cut.zhi -= g * e->ef[5] * 6.0f;

        const float oxlo = e->cut.xlo, oxhi = e->cut.xhi;
        const float oylo = e->cut.ylo, oyhi = e->cut.yhi;
        const float ozlo = e->cut.zlo, ozhi = e->cut.zhi;

        e->cut.xlo = clampf(e->cut.xlo, -25.0f, -0.5f);
        e->cut.xhi = clampf(e->cut.xhi,   0.5f,  25.0f);
        e->cut.ylo = clampf(e->cut.ylo, -25.0f, -0.5f);
        e->cut.yhi = clampf(e->cut.yhi,   0.5f,  25.0f);
        e->cut.zlo = clampf(e->cut.zlo,   2.0f,  25.0f);
        e->cut.zhi = clampf(e->cut.zhi,  15.0f,  45.0f);

        if (e->cut.xhi - e->cut.xlo < 0.5f) {
            e->cut.xlo = -0.25f;
            e->cut.xhi =  0.25f;
        }
        if (e->cut.yhi - e->cut.ylo < 0.5f) {
            e->cut.ylo = -0.25f;
            e->cut.yhi =  0.25f;
        }
        if (e->cut.zhi - e->cut.zlo < 1.0f) {
            e->cut.zlo = 24.5f;
            e->cut.zhi = 25.5f;
        }

        if (e->cut.xlo != oxlo || e->cut.xhi != oxhi ||
            e->cut.ylo != oylo || e->cut.yhi != oyhi ||
            e->cut.zlo != ozlo || e->cut.zhi != ozhi) {
            e->clamped = 1;
        }

        h[6] = (float)((fabsf(e->ef[0]) + fabsf(e->ef[1]) + fabsf(e->ef[2]) +
                        fabsf(e->ef[3]) + fabsf(e->ef[4]) + fabsf(e->ef[5])) / 6.0);
        h[7] = rawmag / 6.0f;
    }

    h[0] = e->cut.xlo;
    h[1] = e->cut.xhi;
    h[2] = e->cut.ylo;
    h[3] = e->cut.yhi;
    h[4] = e->cut.zlo;
    h[5] = e->cut.zhi;
    e->hist_n++;

    memset(e->occ, 0, sizeof(e->occ));
    e->occ_tot = 0;
    e->fb_blocks++;
}

/* One phase's verdict, read from the second half of its snapshots only, so
 * the transient does not pollute it:
 *
 *   diam  spread of the cut inside the window.  diam == 0 is a dead loop.  A
 *         small nonzero diam that stops growing is a fixed point with a
 *         width.  A diam that keeps growing until it sits on the clamps is
 *         self-excitation.
 *   drift mean |p_k - p_{k-1}| of the cut vector: is it still moving.
 *   errf  mean |filtered error|: what the eye finally believes.
 *   err   mean |raw error|: what one 2048-symbol block actually showed.
 *         errf << err is the filter working; err does not shrink with T,
 *         because the world keeps wobbling -- only the reaction stops.
 */
static int phase_report(int idx, uint32_t h0, ph_rec_t *out)
{
    engine_t      *e = &eng[0];
    const uint32_t n = e->hist_n - h0;

    out->valid = 0;
    if (n < 8u) {
        ESP_LOGW(TAG, "phase %d: only %u control steps, no verdict", idx, (unsigned)n);
        return -1;
    }

    const uint32_t half = n / 2u;
    /* The ring only holds FB_HIST snapshots, so the steady window is the last
     * half of the phase clipped to what is still resident.  Reading further
     * back would silently re-read overwritten slots and invent a diameter. */
    const uint32_t win  = (half > FB_HIST) ? FB_HIST : half;
    const uint32_t skip = h0 + n - win;
    double mn[6], mx[6], sum[6], esum = 0.0, esumr = 0.0, dsum = 0.0;
    int    cnt = 0;

    for (int j = 0; j < 6; j++) {
        mn[j]  = 1e9;
        mx[j]  = -1e9;
        sum[j] = 0.0;
    }

    for (uint32_t k = skip; k < h0 + n; k++) {
        const float *p = e->hist[k % FB_HIST];

        for (int j = 0; j < 6; j++) {
            if (p[j] < mn[j]) {
                mn[j] = p[j];
            }
            if (p[j] > mx[j]) {
                mx[j] = p[j];
            }
            sum[j] += p[j];
        }
        esum  += p[6];
        esumr += p[7];

        if (cnt > 0) {
            const float *q = e->hist[(k - 1u) % FB_HIST];
            double       acc = 0.0;

            for (int j = 0; j < 6; j++) {
                const double d = (double)p[j] - (double)q[j];

                acc += d * d;
            }
            dsum += sqrt(acc);
        }
        cnt++;
    }

    double diam = 0.0;

    for (int j = 0; j < 6; j++) {
        if ((mx[j] - mn[j]) > diam) {
            diam = mx[j] - mn[j];
        }
    }

    ESP_LOGW(TAG, "===== phase %d  g=%.2f  T=%d  %u control steps =====",
             idx, e->g, (int)(1.0f / e->alpha + 0.5f), (unsigned)n);
    ESP_LOGW(TAG, "  settled  x[%6.2f %6.2f]  y[%6.2f %6.2f]  z[%6.2f %6.2f]",
             sum[0] / cnt, sum[1] / cnt, sum[2] / cnt,
             sum[3] / cnt, sum[4] / cnt, sum[5] / cnt);
    ESP_LOGW(TAG, "  diam %8.4f  drift %8.4f  errf %6.4f  err %6.4f  %s",
             diam, dsum / (double)((cnt > 1) ? cnt - 1 : 1),
             esum / (double)cnt, esumr / (double)cnt,
             e->clamped ? "CLAMPED" : "");
    ESP_LOGW(TAG, "  h  closed %.4f   open(R) %.4f", e->hlz, eng[1].hlz);

    /* Hand the verdict over so app_main can commit it before the next phase
     * starts; a power cut during the next phase must not lose this one. */
    out->g        = e->g;
    out->T        = (int32_t)(1.0f / e->alpha + 0.5f);
    out->diam     = (float)diam;
    out->drift    = (float)(dsum / (double)((cnt > 1) ? cnt - 1 : 1));
    out->errf     = (float)(esum / (double)cnt);
    out->err      = (float)(esumr / (double)cnt);
    out->h_closed = (float)e->hlz;
    out->h_open   = (float)eng[1].hlz;
    out->steps    = n;
    out->clamped  = (uint8_t)(e->clamped ? 1 : 0);
    out->valid    = 1;
    for (int j = 0; j < 6; j++) {
        out->cut[j] = (float)(sum[j] / (double)cnt);
    }
    return 0;
}

/* one full pipeline, pinned to its own core, touching nothing shared */
static void engine_task(void *arg)
{
    engine_t   *e = (engine_t *)arg;
    lz_state_f_t st;

    lz_init_f(&st, e->x0, e->y0, e->z0);

    int seen_gen = e->reset_gen;

#if CONFIG_BENCH_COUPLE
    uint32_t couple_tick = 0;
#endif

    while (running) {
        /* The integrator state belongs to this task, so a cell boundary asks
         * for a reseed through a generation counter instead of reaching into
         * the state from the reporter's core. */
        if (e->reset_gen != seen_gen) {
            seen_gen = e->reset_gen;
            lz_init_f(&st, e->x0, e->y0, e->z0);
        }
#if CONFIG_BENCH_COUPLE
        /* One exchange per CONFIG_BENCH_COUPLE_EVERY symbols.  Publishing is
         * non-blocking (sixteen bytes into the driver's ring); polling never
         * waits.  Only L talks to the wire: R stays the on-board control arm,
         * so a coupled run carries its own negative control at the same time
         * on the same silicon. */
        if (e->id == 'L') {
            if ((couple_tick++ % CONFIG_BENCH_COUPLE_EVERY) == 0u) {
                (void)clink_publish(&s_link, &st);
            }
            (void)clink_poll(&s_link);

            s_self[0] = st.x;
            s_self[1] = st.y;
            s_self[2] = st.z;
        }
#endif

        for (int i = 0; i < STRIDE; i++) {
#if CONFIG_BENCH_COUPLE
            /* The peer is held constant across the whole stride: the same
             * zero-order hold the host test measured (test_couple.c C8 -- the
             * residual floor is O(dt) precisely because of it).  At g = 0 this
             * call is bit-identical to lz_step_f (test_couple.c C1), so the
             * control arm is exact rather than "approximately" exact. */
            if (e->id == 'L' && s_link.peer_valid) {
                lz_step_f_coupled(&st, &s_link.peer, 0.01f, s_couple_g);
            } else {
                lz_step_f(&st, 0.01f);
            }
#else
            lz_step_f(&st, 0.01f);
#endif
        }
        e->steps += (uint32_t)STRIDE;

        const cut_t *c = &e->cut;
        int a = (st.x < c->xlo) ? 0 : ((st.x <= c->xhi) ? 1 : 2);
        int b = (st.y < c->ylo) ? 0 : ((st.y <= c->yhi) ? 1 : 2);
        int d = (st.z < c->zlo) ? 0 : ((st.z <= c->zhi) ? 1 : 2);
        int sym = a * 9 + b * 3 + d;

#if CONFIG_BENCH_WATCH
        /* A second observer of this very trajectory.  It owns its own quantiser,
         * so whatever it emits can be compared against the cut this loop is
         * steering: two observers, one stream.
         *
         * Only engine L is watched.  L is the engine that closes the loop, so
         * its cut is the live partition to compare against, and watching one
         * trajectory is the whole M1 claim.  The watcher must run above the
         * engines (they never yield), so it is paid for in L's symbols/s; the
         * price is halved by leaving engine R, the open-loop control, alone. */
        if (e->id == 'L') {
            watch_esp_push(0, st.x, st.y, st.z);
        }
#endif

        /* occupancy of the current control block, for the feedback */
        e->occ[0][a]++;
        e->occ[1][b]++;
        e->occ[2][d]++;
        e->occ_tot++;
        if (e->occ_tot >= FB_BLOCK) {
            loop_step(e);
        }

        lz_stream_push(&e->lz, sym);
        e->h1cnt[sym]++;
        if (e->have) {
            e->h2cnt[(int)e->prev * 27 + sym]++;
        }
        e->prev  = (uint8_t)sym;
        e->have  = 1;
        e->syms++;
    }
    vTaskDelete(NULL);
}

/* ---------------------------------------------------------------------------
 * One cell of the (unit, run, phase) matrix.
 *
 * The two units are never switched on at the same instant, so a cell's verdict
 * must not depend on when the board booted, nor on which phase ran before it.
 * Every phase therefore starts from the same deterministic state: the cold
 * initial condition, the initial partition, an empty verdict ring and a shut
 * eye.  What a phase measures is then a function of T alone, which is what
 * makes an A x B x phase matrix meaningful at all -- and it makes a power cut
 * exactly recoverable, because the interrupted cell is simply run again from
 * the top and comes out the same.
 *
 * Both engines are reset together: R is the open-loop reference for L's cell,
 * so the two must share a start or the comparison is not a comparison.
 * ------------------------------------------------------------------------- */
#if CONFIG_BENCH_USBMEM
/* Memory flows: a cell can be a spring (cold box) or a confluence (started
 * from water that pooled on the stick).  Those two must stay distinguishable
 * after the fact, so every cell carries both the flag and the donor's
 * identity -- otherwise a seeded round quietly rewrites history. */
static int     g_seed_used;
static uint8_t g_seed_from[3];
static char    g_unit = '?';   /* app_main sets it once; records carry it */
#endif

#if CONFIG_BENCH_USBMEM_SEED
/* The remembered partition, used by the entry cell only.  Filled by app_main
 * from the stick; stays zero (and unused) when there is no stick. */
static cut_t g_seed_cut;
static int   g_have_seed;

_Static_assert(sizeof(cut_t) == 6 * sizeof(float), "cut_t must be 6 contiguous floats");
#endif

static void cell_begin(int ph, int64_t *t0)
{
    cut_t ic = { -5.0f, 5.0f, -5.0f, 5.0f, 20.0f, 30.0f };

#if CONFIG_BENCH_USBMEM
    g_seed_used = 0;    /* cold unless the branch below says otherwise */
#endif

#if CONFIG_BENCH_USBMEM_SEED
    /* Only phase 0 may start from memory.  Every later cell must start cold,
     * or the matrix stops being a matrix: a cell has to be a function of T
     * alone, not of whatever the stick happened to hold that morning. */
    if (ph == 0 && g_have_seed) {
        ic = g_seed_cut;
        g_seed_used = 1;
    }
#endif

    for (int i = 0; i < 2; i++) {
        engine_t *e = &eng[i];

        e->cut     = ic;
        e->clamped = 0;
        e->hist_n  = 0;

        for (int j = 0; j < 6; j++) {
            e->ef[j] = 0.0f;
        }
        memset(e->occ, 0, sizeof(e->occ));
        memset(e->h1cnt, 0, sizeof(e->h1cnt));
        memset(e->h2cnt, 0, sizeof(e->h2cnt));
        e->occ_tot   = 0;
        e->fb_blocks = 0;
        e->prev      = 0;
        e->have      = 0;

        e->g          = (i == 0) ? PHASES[ph].g : 0.0f;   /* R never closes */
        e->alpha      = (i == 0) ? (1.0f / (float)PHASES[ph].T) : 1.0f;
        e->last_alpha = -1.0f;

        e->reset_gen = e->reset_gen + 1;
    }
    if (t0 != NULL) {
        *t0 = esp_timer_get_time();
    }

#if CONFIG_BENCH_USBMEM
    /* The sweep is the only writer of the ledger context; the watcher reads it
     * and never sets it, so an event can never claim to belong to a cell it did
     * not see.  It is set before the boundary record goes out, so the record
     * names the cell it opens rather than the one that just closed. */
    ledger_set_context(g_rec.runs, (uint16_t)ph);

    {
        ledger_evnt_t e;

        memset(&e, 0, sizeof(e));
        e.unit      = (uint8_t)g_unit;
        e.kind      = LK_CELL;
        e.sev       = (uint8_t)(g_seed_used ? 1 : 0);   /* 1 = warm start */
        e.uptime_us = (uint64_t)esp_timer_get_time();
        e.metric_a  = (float)ph;
        e.metric_b  = (float)PHASE_N;
        e.metric_c  = (float)g_rec.runs;
        usb_mem_event(&e);      /* non-blocking: the cell starts either way */
    }
#endif
}

static void fmt_km(char *buf, size_t n, double v)
{
    if (v >= 1e9) {
        snprintf(buf, n, "%.2fG", v / 1e9);
    } else if (v >= 1e6) {
        snprintf(buf, n, "%.2fM", v / 1e6);
    } else if (v >= 1e3) {
        snprintf(buf, n, "%.1fk", v / 1e3);
    } else {
        snprintf(buf, n, "%.0f", v);
    }
}

#if CONFIG_BENCH_USBMEM
/* Hand one finished cell to the memory lane.  Deliberately fire-and-forget: a
 * missing, full or yanked stick must never change what the sweep does. */
static void mem_export(int phase, const ph_rec_t *p, char unit)
{
    mem_cell_t m;

    memset(&m, 0, sizeof(m));
    m.unit       = (uint8_t)unit;
    m.nphase     = (uint8_t)PHASE_N;
    m.phase      = (uint16_t)phase;
    m.run        = g_rec.runs;
    m.boots      = (uint16_t)g_rec.boots;
    m.T          = (uint16_t)p->T;
    m.g          = p->g;
    m.diam       = p->diam;
    m.drift      = p->drift;
    m.errf       = p->errf;
    m.err        = p->err;
    m.h_closed   = p->h_closed;
    m.h_open     = p->h_open;
    m.ctrl_steps = p->steps;
    m.seed       = (uint8_t)(g_seed_used ? 1 : 0);
    if (g_seed_used) {
        m.code[0] = g_seed_from[0];   /* which spring this water came from */
        m.code[1] = g_seed_from[1];
        m.code[2] = g_seed_from[2];
    }
    for (int j = 0; j < 6; j++) {
        m.cut[j] = p->cut[j];
    }
    usb_mem_save(&m);
}
#endif

void app_main(void)
{
    esp_chip_info_t ci;
    uint8_t         mac[6];

    vTaskDelay(pdMS_TO_TICKS(4000));   /* let the console attach */

    esp_chip_info(&ci);
    esp_read_mac(mac, ESP_MAC_WIFI_STA);

    char unit = (mac[5] < 0x80u) ? 'A' : 'B';

#if CONFIG_BENCH_USBMEM
    g_unit = unit;    /* the ledger records carry it; the sweep uses the local */
#endif

    ESP_LOGI(TAG, "===== chaos-run  unit %c =====", unit);
    ESP_LOGI(TAG, "ESP32-S3  %d core(s)  %d MHz", ci.cores, CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ);
    ESP_LOGI(TAG, "MAC %02x:%02x:%02x:%02x:%02x:%02x",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);

    /* ---- boot: recover whatever the last power cut left behind ---- */
    esp_err_t nerr = nvs_flash_init();

    if (nerr == ESP_ERR_NVS_NO_FREE_PAGES || nerr == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_LOGW(TAG, "nvs needs a wipe (%s), erasing", esp_err_to_name(nerr));
        ESP_ERROR_CHECK(nvs_flash_erase());
        nerr = nvs_flash_init();
    }

    int have_rec = 0;

    if (nerr == ESP_OK) {
        have_rec = rec_load(&g_rec);
    } else {
        ESP_LOGE(TAG, "nvs init failed (%s) -- running without persistence",
                 esp_err_to_name(nerr));
    }

    /* A record written by a firmware with a different sweep is not resumable:
     * phase numbers would point at different conditions. */
    if (have_rec && (int)g_rec.nphase != PHASE_N) {
        ESP_LOGW(TAG, "record holds %u phases, this firmware runs %d -- discarding",
                 (unsigned)g_rec.nphase, PHASE_N);
        have_rec = 0;
    }

    if (!have_rec) {
        memset(&g_rec, 0, sizeof(g_rec));
        g_rec.boots  = 1;
        g_rec.nphase = (uint16_t)PHASE_N;
        ESP_LOGW(TAG, "--- no usable record: run 1 starts at phase 0 ---");
    } else {
        g_rec.boots++;
        rec_dump(&g_rec, "from the last power cycle");

        if (g_rec.cursor >= g_rec.nphase) {
            /* The previous run finished.  Its verdicts were just printed and
             * are about to be replaced, so this is the last chance to read
             * them without having had a console attached during the run. */
            g_rec.runs++;
            g_rec.cursor = 0;
            memset(g_rec.ph, 0, sizeof(g_rec.ph));
            ESP_LOGW(TAG, "--- run %u finished, starting run %u ---",
                     (unsigned)g_rec.runs, (unsigned)(g_rec.runs + 1u));
        } else if (g_rec.cursor == 0u) {
            ESP_LOGW(TAG, "--- run %u: no phase finished yet, starting at phase 0 ---",
                     (unsigned)(g_rec.runs + 1u));
        } else {
            ESP_LOGW(TAG, "--- resuming run %u at phase %u, phases 0..%u are in the record ---",
                     (unsigned)(g_rec.runs + 1u), (unsigned)g_rec.cursor,
                     (unsigned)(g_rec.cursor - 1u));
        }
    }

#if CONFIG_BENCH_USBMEM
    /* Memory lane.  The stick is a second sink for the same numbers; only if
     * SEED is on does it also decide where the entry cell starts.  This runs
     * before the engines exist, so a slow stick costs boot time, not a cell.
     *
     * M2a: it also decides where the *sweep* starts.  NVS is a cache.  A cell
     * reaches the stick before rec_save() runs, so a power cut inside that
     * window leaves NVS pointing at a phase the ledger already holds -- boot
     * would re-run it and write a second copy of the same cell.  The ledger is
     * the record; when the two disagree, it wins. */
    usb_mem_init();
    if (usb_mem_wait_ready(3000)) {
        mem_cell_t m;
        int n = usb_mem_recall(&m);

        if (n > 0) {
            ESP_LOGW(TAG, "usb memory: %d cells, sharpest errf=%.4f (run %u ph %u T=%u)",
                     n, m.errf, m.run, m.phase, m.T);
            /* Remember the spring, so this run's phase 0 can be traced back. */
            g_seed_from[0] = m.unit;
            g_seed_from[1] = (uint8_t)m.run;
            g_seed_from[2] = (uint8_t)m.phase;
#if CONFIG_BENCH_USBMEM_SEED
            memcpy(&g_seed_cut, m.cut, sizeof(g_seed_cut));
            g_have_seed = 1;
            ESP_LOGW(TAG, "usb memory: phase 0 starts from the remembered partition");
#endif
        } else {
            ESP_LOGW(TAG, "usb memory: mounted, nothing to recall (%d)", n);
        }

        /* Tail = the last cell on the stick by (run, phase).  Only ever move the
         * cursor *forward*: a stick behind NVS lost a cell on the way (unplugged
         * mid-write), and rewinding to it would re-run phases that NVS already
         * counted -- duplicates, not recovery. */
        {
            mem_cell_t t;

            if (usb_mem_tail(&t) > 0) {
                const int led_ph = (int)t.phase + 1;    /* the phase after it */

                if (t.run > g_rec.runs ||
                    (t.run == g_rec.runs && led_ph > (int)g_rec.cursor)) {
                    ESP_LOGW(TAG, "ledger ahead of nvs: run %u ph %u+1 (nvs run %u ph %u) -- ledger wins",
                             t.run, t.phase, g_rec.runs, g_rec.cursor);
                    g_rec.runs   = t.run;
                    g_rec.cursor = (uint16_t)(led_ph > PHASE_N ? PHASE_N : led_ph);

                    /* The stick can hold a whole run that NVS never saw finish.
                     * Same invariant the NVS branch above enforces, applied to
                     * the ledger's answer: a finished run opens the next one. */
                    if (g_rec.cursor >= g_rec.nphase) {
                        g_rec.runs++;
                        g_rec.cursor = 0;
                        memset(g_rec.ph, 0, sizeof(g_rec.ph));
                        ESP_LOGW(TAG, "ledger run %u complete: starting run %u at phase 0",
                                 (unsigned)(g_rec.runs - 1u), (unsigned)g_rec.runs);
                    }
                } else if (t.run < g_rec.runs ||
                           (t.run == g_rec.runs && led_ph < (int)g_rec.cursor)) {
                    ESP_LOGW(TAG, "nvs ahead of ledger: run %u ph %u (ledger run %u ph %u)",
                             g_rec.runs, g_rec.cursor, t.run, t.phase);
                }
            }
        }
    } else {
        ESP_LOGW(TAG, "usb memory: no stick found, memory lane idle");
    }
#endif

    const int start_ph = (int)g_rec.cursor;   /* phase this boot begins at */

    /* Pin order is measured, not guessed: 0x3C answers on SCL=18 / SDA=17.
     * No swap retry -- a second call would overwrite the saved pins and make
     * every later background recovery probe the wrong wires. */
    int have_oled = (oled_init(OLED_SCL, OLED_SDA) == 0);

    /* Draw the banner regardless of whether the panel answered.  The
     * framebuffer is plain RAM, so if the panel powers up later the driver
     * flushes this content on its first successful probe. */
    oled_clear();
    oled_printf(0, "chaos-run  unit %c", unit);
    oled_printf(1, "S3 240MHz 2core");
    oled_printf(2, "oled scl%d sda%d", OLED_SCL, OLED_SDA);
    oled_printf(3, "blk %d  x2", BLOCK_LEN);
    oled_printf(4, "run %u ph %d/%d", (unsigned)(g_rec.runs + 1u),
                start_ph, PHASE_N);
    oled_flush();

    if (!have_oled) {
        ESP_LOGW(TAG, "no panel yet, UART only (will keep retrying in background)");
    }

    eng[0].id = 'L';
    eng[0].x0 = 1.0f;
    eng[0].y0 = 1.0f;
    eng[0].z0 = 1.0f;
    eng[0].core = 0;

    eng[1].id = 'R';
    eng[1].x0 = 1.0f;
    eng[1].y0 = 1.0f;
    eng[1].z0 = 1.01f;
    eng[1].core = 1;

    /* The phase we boot into is just a cell like any other, so it is opened by
     * the same call that opens every later phase.  Boot skew cannot change a
     * verdict because nothing about the cell depends on when boot happened. */
    cell_begin(start_ph, NULL);

    for (int i = 0; i < 2; i++) {
        if (lz_stream_init(&eng[i].lz, BLOCK_LEN) != 0) {
            ESP_LOGE(TAG, "engine %c dictionary alloc failed", eng[i].id);
            return;
        }
        lz_stream_set_block(&eng[i].lz, BLOCK_LEN);
    }

    /* Must happen BEFORE the engines are created: app_main runs at priority 1
     * and engine_task never blocks, so once it exists on this core nothing
     * below this point would ever run. */
    vTaskPrioritySet(NULL, 7);

#if CONFIG_BENCH_WATCH
    /* Before the engines, so the rings exist before the first sample.  If it
     * fails the matrix run still proceeds: the watcher is an observer, and an
     * observer that cannot start must not take the experiment with it. */
    watch_esp_set_unit(unit);   /* before the task exists, so no event beats it */
    if (watch_esp_start() != 0) {
        ESP_LOGW(TAG, "watcher did not start; the run is unaffected");
    } else {
        ESP_LOGI(TAG, "watcher up: 2 rings of 2048 samples");
    }
#endif

#if CONFIG_BENCH_COUPLE
    s_couple_g = (float)CONFIG_BENCH_COUPLE_GAIN_X100 / 100.0f;

    if (clink_open(&s_link, 1, CONFIG_BENCH_COUPLE_GPIO_TX,
                   CONFIG_BENCH_COUPLE_GPIO_RX,
                   CONFIG_BENCH_COUPLE_BAUD) == ESP_OK) {
        ESP_LOGI(TAG, "couple link up: uart1 tx=%d rx=%d %d baud g=%.2f every %d sym",
                 CONFIG_BENCH_COUPLE_GPIO_TX, CONFIG_BENCH_COUPLE_GPIO_RX,
                 CONFIG_BENCH_COUPLE_BAUD, (double)s_couple_g,
                 CONFIG_BENCH_COUPLE_EVERY);
    } else {
        /* Not fatal: the board keeps running and the run is simply the
         * uncoupled one.  Better than refusing to start, because a dead link
         * must not be able to destroy a cell that is already in progress. */
        ESP_LOGW(TAG, "couple link did not open; L runs uncoupled");
    }
#endif

    for (int i = 0; i < 2; i++) {
        xTaskCreatePinnedToCore(engine_task, "engine", 4096, &eng[i], 6, NULL, eng[i].core);
    }
    ESP_LOGI(TAG, "engine L on core 0, engine R on core 1, block %d", BLOCK_LEN);

#if CONFIG_BENCH_MESH
    /* Wireless mini-team lane.  mesh_init(false) joins the ESP-MESH as a CHILD
     * of the coordinator (classic ESP32 root).  It starts Wi-Fi + the mesh
     * stack, which will cost some engine throughput (expected).  The engines
     * are already running on both cores and are never disturbed. */
    mesh_init(false);
    tinyml_init(&g_tm);
#if CONFIG_BENCH_JUDGE
    /* Before the RX task exists: the task routes AS* lines into this queue the
     * moment it runs, and a missing queue would drop the first request. */
    judge_start(unit);
#endif
    /* S2-09: the MicroPython task lane.  The symbols are weak declarations:
     * only the build-s2-mpy-* builds link the component, every other build
     * sees NULL and behaves exactly as before. */
    if (s2_task_start != NULL) {
        if (s2_task_set_emit != NULL) {
            s2_task_set_emit(mesh_broadcast);
        }
        if (s2_task_start() != 0) {
            ESP_LOGE(TAG, "MicroPython task lane did not start");
        }
    }
    /* RX 任务在 mesh 起来之后创建：它一存在就会去收，所以队列得先有。 */
    if (xTaskCreatePinnedToCore(mesh_rx_task, "mesh_rx", 4096,
                                (void *)(intptr_t)unit, 7, NULL, 1) != pdPASS) {
        ESP_LOGE(TAG, "mesh_rx task did not start; tasks will only be read on the 1 s tick");
    }
#if CONFIG_BENCH_BB
    /* The storage task waits for the card itself, so it can start here even
     * before usb_mem has finished mounting. */
    s_bbq = xQueueCreate(8, sizeof(bb_item_t));
    if (s_bbq == NULL ||
        xTaskCreatePinnedToCore(bb_task, "bb", 6144, NULL, 6, NULL, 0) != pdPASS) {
        ESP_LOGE(TAG, "bb lane did not start; nothing will be recorded");
    }
#endif
    ESP_LOGI(TAG, "mesh child up (unit %c), TinyML ready", unit);
#endif

    int64_t  last_us    = esp_timer_get_time();
    uint32_t last_steps[2] = { 0, 0 };
    uint32_t last_syms[2]  = { 0, 0 };
    int      tick = 0;

    int      phase       = start_ph;
    int64_t  phase_t0    = esp_timer_get_time();
    uint32_t phase_hist0 = eng[0].hist_n;

    /* Commit the boot decision before the first block runs: boots/runs/cursor
     * must be durable even if the power dies 3 s into the first phase. */
    rec_save(&g_rec);

    ESP_LOGW(TAG, "--- phase %d: g=%.2f T=%d for %d s ---",
             phase, PHASES[phase].g, PHASES[phase].T, PHASES[phase].secs);

    while (1) {
        vTaskDelay(pdMS_TO_TICKS(1000));

        int64_t now = esp_timer_get_time();
        double  dt  = (double)(now - last_us) / 1e6;

        for (int i = 0; i < 2; i++) {
            uint32_t s = eng[i].steps;
            uint32_t y = eng[i].syms;

            eng[i].rate_steps = (double)(s - last_steps[i]) / dt;
            eng[i].rate_syms  = (double)(y - last_syms[i]) / dt;
            last_steps[i]     = s;
            last_syms[i]      = y;

            eng[i].h1   = shannon(eng[i].h1cnt, 27);
            eng[i].h2h1 = shannon(eng[i].h2cnt, 27 * 27) - eng[i].h1;
            eng[i].hlz  = lz_stream_rate(&eng[i].lz);
        }
        last_us = now;
        tick++;

        /* ---- closed loop: advance the gain sweep ---- */
        if (phase < PHASE_N &&
            (double)(now - phase_t0) / 1e6 >= (double)PHASES[phase].secs) {
            ph_rec_t pr;

            memset(&pr, 0, sizeof(pr));
            if (phase_report(phase, phase_hist0, &pr) == 0) {
                g_rec.ph[phase] = pr;
#if CONFIG_BENCH_USBMEM
                mem_export(phase, &pr, unit);
#endif
            }
            phase++;
            g_rec.cursor = (uint16_t)phase;

            if (phase < PHASE_N) {
                rec_save(&g_rec);      /* this phase can no longer be lost */
                cell_begin(phase, &phase_t0);   /* ring emptied: h0 is 0 */
                phase_hist0 = 0;
                ESP_LOGW(TAG, "--- phase %d: g=%.2f T=%d for %d s ---",
                         phase, PHASES[phase].g, PHASES[phase].T, PHASES[phase].secs);
            } else {
                /* M2a: a finished run opens the next one instead of stopping the
                 * engines.  The EVNT goes out while g_rec still names the run
                 * that ended, so it lands between that run's last cell and the
                 * next one's first: its position *is* the run boundary, which
                 * is why the record needs no run field of its own. */
#if CONFIG_BENCH_USBMEM
                {
                    ledger_evnt_t e;

                    memset(&e, 0, sizeof(e));
                    e.unit = (uint8_t)unit;
                    e.kind = LK_RUN_END;
                    e.sev  = 1;
                    usb_mem_event(&e);   /* non-blocking: the sweep waits for nobody */
                }
#endif
                g_rec.runs++;
                g_rec.cursor = 0;
                /* A new run inherits no verdict from the old one; keeping ph[]
                 * would make the first cell of run N+1 look like a repeat. */
                memset(g_rec.ph, 0, sizeof(g_rec.ph));
                rec_save(&g_rec);      /* durable before the next cell starts */

                phase       = 0;
                cell_begin(0, &phase_t0);
                phase_hist0 = 0;

                ESP_LOGW(TAG, "--- run %u phase 0: g=%.2f T=%d for %d s ---",
                         (unsigned)g_rec.runs, PHASES[0].g, PHASES[0].T, PHASES[0].secs);
                ESP_LOGI(TAG, "autorun: run %u/unbounded", (unsigned)g_rec.runs);
            }
        }

#if CONFIG_BENCH_MESH
        /* Wireless harness: learn one TinyML step locally every second.  The
         * mesh queue is NOT read here any more -- mesh_rx_task owns it and
         * blocks on it, so a task does not have to wait for this tick. */
        {
            float feat[3];
            feat[0] = (float)eng[0].h1;         /* entropy rate */
            feat[1] = (float)eng[0].h2h1;       /* order-2 correction */
            feat[2] = (float)eng[0].hlz;        /* LZ78 rate */

            /* The inference was only ever passed to handle_mesh_task, which
             * ignored it; keep the forward pass so the rhythm is unchanged. */
            (void)tinyml_forward(&g_tm, feat);
            float target = (feat[0] > 1.0f && feat[0] < 2.5f) ? 1.0f : 0.0f;
            tinyml_train(&g_tm, feat, target, 0.05f);
        }
#endif

        /* Resting means quiet.  A hundred seconds of six lines a second is a
         * lot of wire for a number that is only interesting once per cell, so
         * speak every tenth second -- but always for the first two seconds of
         * a cell, so the start of a cell is never missed.  This also drops the
         * panel refresh to the same rate, which the flaky I2C cable likes. */
        if ((tick % 10 != 0) && ((now - phase_t0) >= 2000000)) {
            continue;
        }

        ESP_LOGI(TAG, "");
        ESP_LOGI(TAG, "unit %c  t=%6.1f s  tick %d", unit, (double)now / 1e6, tick);
        for (int i = 0; i < 2; i++) {
            ESP_LOGI(TAG, "  %c  %8.0f steps/s  %8.0f sym/s  h=%6.4f  H1=%.4f dH=%.4f",
                     eng[i].id, eng[i].rate_steps, eng[i].rate_syms,
                     eng[i].hlz, eng[i].h1, eng[i].h2h1);
        }
        ESP_LOGI(TAG, "  cut x[%6.2f %6.2f] y[%6.2f %6.2f] z[%6.2f %6.2f]  g=%.2f",
                 eng[0].cut.xlo, eng[0].cut.xhi, eng[0].cut.ylo,
                 eng[0].cut.yhi, eng[0].cut.zlo, eng[0].cut.zhi, (double)eng[0].g);
        ESP_LOGI(TAG, "  L n=%ld blk=%ld   R n=%ld blk=%ld",
                 eng[0].lz.n_seen, eng[0].lz.blocks,
                 eng[1].lz.n_seen, eng[1].lz.blocks);

#if CONFIG_BENCH_COUPLE
        {
            char  lk[192];
            float dx = s_self[0] - s_link.peer.x;
            float dy = s_self[1] - s_link.peer.y;
            float dz = s_self[2] - s_link.peer.z;

            clink_report(&s_link, lk, sizeof(lk));
            ESP_LOGI(TAG, "  %s", lk);

            /* resid is the order parameter of the two-unit claim: O(10) while
             * the pair is independent, ~1e-5 once the manifold holds.  The age
             * is printed next to it on purpose -- a small residual with a stale
             * peer is not evidence of coupling, it is evidence of a frozen
             * link, and the two look identical in a log unless both numbers
             * are there. */
            ESP_LOGI(TAG, "  coupled pair: g=%.2f resid=%.3e peer=%s",
                     (double)s_couple_g,
                     sqrt((double)(dx * dx + dy * dy + dz * dz)),
                     s_link.peer_valid ? "live" : "absent");
        }
#endif
        ESP_LOGI(TAG, "  heap int %u  psram %u",
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));

        {
            char a[8], b[8];

            oled_clear();
            oled_printf(0, "unit %c  t %5.0fs", unit, (double)now / 1e6);

            fmt_km(a, sizeof(a), eng[0].rate_steps);
            fmt_km(b, sizeof(b), eng[1].rate_steps);
            oled_printf(1, "L%s R%s st/s", a, b);

            fmt_km(a, sizeof(a), eng[0].rate_syms);
            fmt_km(b, sizeof(b), eng[1].rate_syms);
            oled_printf(2, "L%s R%s sy/s", a, b);

            oled_printf(3, "h %.4f / %.4f", eng[0].hlz, eng[1].hlz);
            oled_printf(4, "H1 %.3f dH %.3f", eng[0].h1, eng[0].h2h1);

            oled_printf(5, "g%.2f T%d", (double)eng[0].g,
                        (int)(1.0f / eng[0].alpha + 0.5f));

            oled_flush();
        }
    }
}
