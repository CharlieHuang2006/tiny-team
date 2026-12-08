/* judge -- see judge.h.  This file is platform glue: RAM, card, radio. */
#include <stdio.h>
#include <string.h>
#include <stdarg.h>
#include <errno.h>
#include <sys/stat.h>

#include "sdkconfig.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

#include "judge.h"
#include "judge_lib.h"
#include "ledger.h"
#include "mesh.h"
#if CONFIG_BENCH_USBMEM
#include "usb_mem.h"
#endif

static const char *TAG = "judge";

#define JUDGE_Q         16
#define JUDGE_MAN_PATH  "/usb/s2/ans/ans.man"
#define JUDGE_LIB_DIR   "/usb/s2/ans"
#define JUDGE_LIB_PATH  JUDGE_LIB_DIR "/ans.bin"

typedef struct {
    uint16_t len;
    char     line[256];
} ji_t;

static QueueHandle_t s_q;
static char          s_unit;
static uint8_t      *s_asm;      /* where a transfer is assembled            */
static uint8_t      *s_lib;      /* the committed index, judging reads this */
static jl_lib_t      s_lv;
static int           s_ready;
static uint32_t      s_bank;
static uint32_t      s_count;
static uint32_t      s_lib_len;
static uint8_t       s_digest[32];
static jl_session_t  s_sess;
static jl_up_t       s_up;
static int           s_mode;     /* 0 idle, 1 ASU upload, 2 ASS sync         */
static int           s_bad_left; /* ASJ test hook: force this many verdicts   */
static char          s_bad_verdict[8] = "FAIL";

/* B also writes its own verdict to the black-box lane.  Declared in
 * bench_main.c under CONFIG_BENCH_BB; A never links that symbol because the
 * build has no BB lane at all. */
#if CONFIG_BENCH_BB
extern void bb_local_line(const char *line, int len);
#endif

static void reply(const char *line, int len)
{
    if (line == NULL || len <= 0) {
        return;
    }
    mesh_broadcast(line, len);
#if CONFIG_BENCH_BB
    if (s_unit == 'B') {
        bb_local_line(line, len);
    }
#endif
}

static void say(const char *fmt, ...)
{
    char    b[160];
    va_list ap;
    int     n;

    va_start(ap, fmt);
    n = vsnprintf(b, sizeof(b), fmt, ap);
    va_end(ap);
    if (n > 0) {
        reply(b, n < (int)sizeof(b) ? n : (int)sizeof(b) - 1);
    }
}

#if CONFIG_BENCH_USBMEM
/* Write the image, then its manifest.  rename() is not usable on this VFS
 * (S2-03 measured it), so the order is the guarantee: a power cut between the
 * two leaves the old manifest next to a new ans.bin, the digests disagree, and
 * the next boot refuses to load rather than trusting a half-written library. */
static int card_write(const uint8_t *buf, uint32_t len)
{
    FILE   *f;
    uint8_t man[JUDGE_MAN_LEN];
    size_t  n;

    mkdir("/usb/s2", 0777);
    mkdir(JUDGE_LIB_DIR, 0777);

    f = fopen(JUDGE_LIB_PATH, "wb");
    if (f == NULL) {
        ESP_LOGE(TAG, "open %s: errno %d", JUDGE_LIB_PATH, errno);
        return -1;
    }
    n = fwrite(buf, 1, len, f);
    if (n != len || fclose(f) != 0) {
        ESP_LOGE(TAG, "write ans.bin: %u/%u", (unsigned)n, (unsigned)len);
        return -2;
    }

    jl_manifest(buf, len, man);
    f = fopen(JUDGE_MAN_PATH, "wb");
    if (f == NULL) {
        ESP_LOGE(TAG, "open %s: errno %d", JUDGE_MAN_PATH, errno);
        return -3;
    }
    n = fwrite(man, 1, sizeof(man), f);
    if (n != sizeof(man) || fclose(f) != 0) {
        ESP_LOGE(TAG, "write ans.man: %u/%u", (unsigned)n, (unsigned)sizeof(man));
        return -4;
    }
    return 0;
}

/* Read ans.bin, and only hand it back if ans.man agrees with it. */
static int card_load(uint8_t *buf, uint32_t cap, uint32_t *out_len)
{
    uint8_t man[JUDGE_MAN_LEN];
    uint8_t d[32];
    FILE   *f;
    size_t  n, got = 0;

    f = fopen(JUDGE_MAN_PATH, "rb");
    if (f == NULL) {
        return -1;
    }
    n = fread(man, 1, sizeof(man), f);
    fclose(f);
    if (n != sizeof(man) || jl_manifest_check(man, (uint32_t)n) != 0) {
        ESP_LOGW(TAG, "ans.man missing or corrupt");
        return -2;
    }

    f = fopen(JUDGE_LIB_PATH, "rb");
    if (f == NULL) {
        return -3;
    }
    while (got < cap) {
        size_t r = fread(buf + got, 1, cap - got, f);

        if (r == 0) {
            break;
        }
        got += r;
    }
    /* One more byte means the file is larger than the ceiling: refuse, do not
     * silently judge a truncated index. */
    if (got == cap && fgetc(f) != EOF) {
        fclose(f);
        ESP_LOGW(TAG, "ans.bin larger than %u B", (unsigned)cap);
        return -4;
    }
    fclose(f);

    ledger_sha256(buf, (uint32_t)got, d);
    if (memcmp(d, man + 12, 32) != 0) {
        ESP_LOGW(TAG, "ans.bin digest does not match ans.man");
        return -5;
    }
    *out_len = (uint32_t)got;
    return 0;
}
#endif /* CONFIG_BENCH_USBMEM */

static void install(const uint8_t *buf, uint32_t len, uint32_t bank)
{
    memcpy(s_lib, buf, len);
    if (jl_lib_open(s_lib, len, &s_lv) != 0) {
        s_ready = 0;
        return;
    }
    ledger_sha256(s_lib, len, s_digest);
    s_count = jl_up_count(s_lib, len);
    s_lib_len = len;
    s_bank  = bank;
    s_ready = 1;
    jl_session_init(&s_sess, &s_lv);
    jl_session_set_judge(&s_sess, s_unit);
    ESP_LOGI(TAG, "library ready: bank %lu, %lu entries, %lu B",
             (unsigned long)bank, (unsigned long)s_count, (unsigned long)len);
}

static void digest_hex(char out[65])
{
    static const char *H = "0123456789abcdef";
    int i;

    for (i = 0; i < 32; i++) {
        out[i * 2]     = H[s_digest[i] >> 4];
        out[i * 2 + 1] = H[s_digest[i] & 0x0f];
    }
    out[64] = '\0';
}

static void transfer_done(void)
{
    uint32_t len = s_up.length;
    uint32_t bank = s_up.bank;
    int      up = (s_mode == 1);

    s_mode = 0;
    if (jl_up_check(&s_up) != 0) {
        ESP_LOGW(TAG, "%s: %lu/%lu bytes, digest mismatch",
                 up ? "upload" : "sync", (unsigned long)s_up.bytes,
                 (unsigned long)len);
        say("ASE|%s|sha_mismatch\n", up ? "bank" : "sync");
        return;
    }
    if (jl_lib_check(s_asm, len) != 0) {
        say("ASE|%s|bad_library\n", up ? "bank" : "sync");
        return;
    }
#if CONFIG_BENCH_USBMEM
    if (up) {
        int w = card_write(s_asm, len);

        if (w != 0) {
            say("ASE|bank|card_write\n");
            return;
        }
    }
#endif
    install(s_asm, len, bank);
    if (!s_ready) {
        say("ASE|%s|bad_library\n", up ? "bank" : "sync");
        return;
    }
    {
        char h[65];

        digest_hex(h);
        if (up) {
            say("ASUOK|%lu|%lu|%s\n", (unsigned long)bank,
                (unsigned long)s_count, h);
        } else {
            say("ASYOK|%lu|%lu|%s\n", (unsigned long)bank,
                (unsigned long)s_count, h);
        }
    }
}

static void do_judge(const char *line, int len)
{
    char out[JUDGE_LINE_MAX + 1];
    int  r;

    if (!s_ready) {
        /* A judge with no index can only say ERROR -- and it still has to say
         * it, because silence would look like a lost frame. */
        if (strncmp(line, "ASQ|", 4) == 0) {
            unsigned long req = 0, task = 0, cid = 0;

            sscanf(line, "ASQ|%lu|%lu|%lu", &req, &task, &cid);
            r = jl_error_reply(out, (int)sizeof(out), (uint32_t)req,
                               (uint32_t)task, (uint32_t)cid, s_unit);
            if (r > 0) {
                reply(out, r);
            }
        }
        return;
    }

    r = jl_session_feed(&s_sess, line, len, out, (int)sizeof(out));
    if (r <= 0) {
        return;
    }
    if (s_bad_left > 0 && strncmp(out, "ASR|", 4) == 0) {
        uint32_t q = 0, t = 0, c = 0;
        char     v[8];
        uint8_t  sha[32];
        char     j = 0;

        if (jl_parse_asr(out, r, &q, &t, &c, v, sha, &j) == 0) {
            s_bad_left--;
            r = jl_reply(out, (int)sizeof(out), q, t, c, s_bad_verdict, sha, j);
            ESP_LOGW(TAG, "ASJ: forced %s on req %lu (%d left)",
                     s_bad_verdict, (unsigned long)q, s_bad_left);
        }
    }
    if (r > 0) {
        reply(out, r);
    }
}

/* B originates the index sync.  The coordinator is what puts ASS on A's wire,
 * and it only does that for a frame that came from B (ass_relay in main.c). */
static void do_sync(uint32_t bank)
{
    char     h[65];
    char     line[JUDGE_LINE_MAX + 1];
    uint32_t len, n, i;
    int      w;

    if (!s_ready || s_unit != 'B') {
        say("ASE|sync|not_ready\n");
        return;
    }
    digest_hex(h);
    len = s_lib_len;
    n = (len + JUDGE_CHUNK - 1) / JUDGE_CHUNK;
    w = snprintf(line, sizeof(line), "ASS|%lu|%lu|%s\n", (unsigned long)bank,
                 (unsigned long)len, h);
    if (w <= 0 || w >= (int)sizeof(line)) {
        return;
    }
    mesh_broadcast(line, w);

    for (i = 0; i < n; i++) {
        uint32_t off = i * JUDGE_CHUNK;
        uint32_t take = (len - off > JUDGE_CHUNK) ? JUDGE_CHUNK : len - off;
        char     b64[JUDGE_CHUNK * 2 + 4];

        w = jl_b64_encode(s_lib + off, (int)take, b64, (int)sizeof(b64));
        if (w <= 0) {
            break;
        }
        /* jl_b64_encode returns a length, it does not terminate the string.
         * Without this line strdup-by-snprintf read whatever followed the
         * last '=' on the stack, and A received a fragment with 9 bytes of
         * garbage -- refused, correctly, as bad base64. */
        b64[w] = '\0';
        w = snprintf(line, sizeof(line), "AS2|%lu|%lu|%lu|%s\n",
                     (unsigned long)bank, (unsigned long)i, (unsigned long)n, b64);
        if (w <= 0 || w >= (int)sizeof(line)) {
            break;
        }
        mesh_broadcast(line, w);
        /* The radio queue is 16 deep and shared with black-box traffic; 20 ms
         * a frame keeps a 1 MB library under three minutes without a single
         * rxq_full. */
        vTaskDelay(pdMS_TO_TICKS(20));
    }
    say("ASYS|%lu|%lu|%lu\n", (unsigned long)bank, (unsigned long)n,
        (unsigned long)len);
    ESP_LOGI(TAG, "sync sent: bank %lu, %lu B in %lu fragments",
             (unsigned long)bank, (unsigned long)len, (unsigned long)n);
}

static void do_asl(void)
{
    char    out[128];
    int     n = jl_status(out, (int)sizeof(out), s_unit, s_ready, s_count,
                          s_digest);

    if (n > 0) {
        reply(out, n);
    }
}

#if CONFIG_BENCH_USBMEM
static void do_asv(void)
{
    uint32_t len = 0;
    char     out[128];
    int      n;

    if (s_unit != 'B') {
        return;
    }
    if (card_load(s_asm, JUDGE_LIB_MAX, &len) != 0) {
        say("ASE|card|read\n");
        return;
    }
    n = jl_asv(out, (int)sizeof(out), s_unit, jl_up_count(s_asm, len), s_asm, len);
    if (n > 0) {
        reply(out, n);
    }
}
#endif

static void judge_task(void *arg)
{
    (void)arg;

#if CONFIG_BENCH_USBMEM
    if (s_unit == 'B') {
        uint32_t len = 0;

        if (!usb_mem_wait_ready(60000)) {
            ESP_LOGW(TAG, "no card within 60 s; judging waits for one");
        } else if (card_load(s_asm, JUDGE_LIB_MAX, &len) == 0) {
            install(s_asm, len, 0);
        } else {
            ESP_LOGW(TAG, "no usable ans.bin on the card yet");
        }
    }
#endif

    for (;;) {
        ji_t it;
        int  r = JL_UP_ERR;

        if (xQueueReceive(s_q, &it, pdMS_TO_TICKS(500)) != pdTRUE) {
            continue;
        }
        if (it.len < (int)sizeof(it.line)) {
            it.line[it.len] = '\0';
        }

        if (strncmp(it.line, "ASU|", 4) == 0) {
            if (s_unit != 'B') {
                ESP_LOGW(TAG, "ASU on A: refused (only B may take an upload)");
                continue;
            }
            s_mode = 1;
            r = jl_up_feed(&s_up, it.line, it.len, 1);
        } else if (strncmp(it.line, "ASS|", 4) == 0) {
            if (s_unit != 'A') {
                ESP_LOGW(TAG, "ASS on B: refused (only A syncs an index)");
                continue;
            }
            s_mode = 2;
            r = jl_up_feed(&s_up, it.line, it.len, 0);
        } else if (strncmp(it.line, "AS2|", 4) == 0) {
            r = jl_up_feed(&s_up, it.line, it.len, s_unit == 'B');
        } else if (strncmp(it.line, "ASQ|", 4) == 0 ||
                   strncmp(it.line, "AS1|", 4) == 0) {
            do_judge(it.line, it.len);
            continue;
        } else if (strncmp(it.line, "ASY|", 4) == 0) {
            unsigned long b = 0;

            sscanf(it.line, "ASY|%lu", &b);
            do_sync((uint32_t)b);
            continue;
        } else if (strncmp(it.line, "ASL|", 4) == 0) {
            do_asl();
            continue;
        } else if (strncmp(it.line, "ASV|", 4) == 0) {
#if CONFIG_BENCH_USBMEM
            do_asv();
#endif
            continue;
        } else if (strncmp(it.line, "ASJ|", 4) == 0) {
            char          word[8] = { 0 };
            char          who = 0;
            unsigned long n = 0;

            if (sscanf(it.line, "ASJ|%7[^|]|%c|%lu", word, &who, &n) == 3 &&
                who == s_unit) {
                snprintf(s_bad_verdict, sizeof(s_bad_verdict), "%s", word);
                s_bad_left = (int)n;
                ESP_LOGW(TAG, "ASJ: next %lu verdicts will be %s", n, word);
            }
            continue;
        } else {
            continue;
        }

        ESP_LOGI(TAG, "%.4s -> r=%d (mode %d, up %lu/%lu)", it.line, r, s_mode,
                 (unsigned long)s_up.have, (unsigned long)s_up.nfrag);
        if (r == JL_UP_DONE) {
            transfer_done();
        } else if (r == JL_UP_FULL) {
            s_mode = 0;
            ESP_LOGW(TAG, "transfer larger than %u B", (unsigned)JUDGE_LIB_MAX);
        } else if (r < 0) {
            ESP_LOGW(TAG, "rejected len=%d: %.200s", it.len, it.line);
            s_mode = 0;     /* a refused frame leaves nothing half-open */
        }
    }
}

void judge_start(char unit)
{
    s_unit = unit;
    s_asm = heap_caps_malloc(JUDGE_LIB_MAX, MALLOC_CAP_SPIRAM);
    s_lib = heap_caps_malloc(JUDGE_LIB_MAX, MALLOC_CAP_SPIRAM);
    s_q   = xQueueCreate(JUDGE_Q, sizeof(ji_t));
    if (s_asm == NULL || s_lib == NULL || s_q == NULL) {
        ESP_LOGE(TAG, "no PSRAM for the judge (%p %p %p); judging unavailable",
                 s_asm, s_lib, s_q);
        return;
    }
    jl_up_init(&s_up, s_asm, JUDGE_LIB_MAX);
    memset(&s_lv, 0, sizeof(s_lv));
    jl_session_init(&s_sess, &s_lv);
    jl_session_set_judge(&s_sess, s_unit);
    if (xTaskCreatePinnedToCore(judge_task, "judge", 6144, NULL, 6, NULL, 0) != pdPASS) {
        ESP_LOGE(TAG, "judge task did not start");
    }
}

int judge_post(const char *line, int len)
{
    ji_t it;

    if (s_q == NULL || line == NULL || len <= 0 ||
        len >= (int)sizeof(it.line)) {
        return 0;
    }
    if (strncmp(line, "AS", 2) != 0) {
        return 0;
    }
    /* Each unit refuses the header it must never see, before it reaches the
     * queue, so a spoof is one log line and no state. */
    if (s_unit == 'B' && strncmp(line, "ASS|", 4) == 0) {
        return 0;
    }
    if (s_unit == 'A' && strncmp(line, "ASU|", 4) == 0) {
        return 0;
    }
    memcpy(it.line, line, (size_t)len);
    it.len = (uint16_t)len;
    return (xQueueSend(s_q, &it, 0) == pdTRUE) ? 1 : 0;
}


