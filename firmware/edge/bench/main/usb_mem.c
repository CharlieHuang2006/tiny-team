/*
 * usb_mem -- the stick as the bench's long-term memory, and the ledger's only
 * writer.
 *
 * Two kinds of record share the file, the slot size and the hash chain:
 *
 *   CELL  a finished cell, written by the sweep
 *   EVNT  something the watcher saw, written by whoever saw it
 *
 * Both go through one queue and one task, because the chain has to describe the
 * order the records were *produced*, not the order two tasks happened to win a
 * filesystem race.  The chain is advanced here, at write time, and never in the
 * producer's context: a seq burned on a record that never reached the stick
 * leaves a hole no reader can tell from a deletion.
 *
 * Every record carries its own CRC and is revalidated on read, so a torn write
 * (cable yanked mid-append) costs at most the one record being written.
 */
#include <string.h>
#include <stdio.h>
#include <stddef.h>
#include <errno.h>
#include <sys/stat.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"

#include "esp_log.h"
#include "esp_err.h"
#include "esp_vfs_fat.h"

#include "usb/usb_host.h"
#include "usb/msc_host.h"
#include "usb/msc_host_vfs.h"

#include "ledger.h"
#include "usb_mem.h"
#if CONFIG_BENCH_S2_PROBE
#include "s2_probe.h"
#endif

_Static_assert(sizeof(mem_cell_t)    == LEDGER_REC_SIZE, "cell must be 128 bytes");
_Static_assert(sizeof(ledger_evnt_t) == LEDGER_REC_SIZE, "evnt must be 128 bytes");
_Static_assert(sizeof(ledger_knwl_t) == LEDGER_REC_SIZE, "knwl must be 128 bytes");

static const char *TAG = "usbmem";

#define MNT_PATH  "/usb"
#define MEM_DIR   MNT_PATH "/chaos"
#define SEG_BYTES (8L * 1024L * 1024L)   /* 65536 records, then mem.001 ... */
#define TX_DEPTH  64                     /* queued records: a stick may be slow,
                                          * but it must not cost a phase */
#define KNWL_MAX  8

typedef enum { UM_CONN, UM_DISC } um_id_t;
typedef struct { um_id_t id; uint8_t addr; } um_evt_t;

typedef enum { TAG_CELL, TAG_EVNT } um_tag_t;

/* One queue for both record types.  Two queues would let the consumer alternate
 * between them, and the chain would then describe an interleaving that never
 * happened. */
typedef struct {
    uint8_t tag;
    uint8_t pad[3];
    union {
        mem_cell_t    c;
        ledger_evnt_t e;
    } u;
} um_item_t;

static QueueHandle_t     s_q;
static QueueHandle_t     s_tx_q;      /* records waiting for the stick */
static SemaphoreHandle_t s_lock;      /* guards the filesystem and the ledger */

static volatile bool s_mounted;       /* vfs registered */
static volatile bool s_ready;         /* mounted and scanned at least once */
static volatile bool s_scanned;

static mem_cell_t s_best;             /* sharpest remembered cell */
static int        s_ncells = -1;

/* Ledger state.  A replay rewrites all of it from the stick; the writer then
 * advances it one record at a time.  Nothing else may touch it. */
static uint8_t       s_chain[LEDGER_CHAIN_LEN];
static uint64_t      s_seq;           /* index of the *next* record */
static int           s_seg;           /* 0 = mem.bin, then mem.001, mem.002 */
static long          s_seg_bytes;
static mem_cell_t    s_tail;          /* last valid cell by (run, phase) */
static bool          s_have_tail;
static ledger_knwl_t s_knwl[KNWL_MAX];
static int           s_nknwl;
static char          s_unit;          /* from the last CELL, for MOUNT */
static volatile long s_evdrop;
static long          s_chain_fail;
static char          s_path[48];

/* What the UART last heard about the ledger.  The mount scan, the boot tail and
 * the verify step all replay the same bytes; printing the same line three times
 * would make one history look like three events. */
static bool          s_ann_valid;
static uint64_t      s_ann_seq;
static uint8_t       s_ann_chain[LEDGER_CHAIN_LEN];

/* Segment names are positional, and mem.bin is segment 0: the records already
 * on a stick live there, and a chain that started at mem.000 would start after
 * them. */
static const char *seg_path(int seg)
{
    if (seg == 0) {
        snprintf(s_path, sizeof(s_path), "%s/mem.bin", MEM_DIR);
    } else {
        snprintf(s_path, sizeof(s_path), "%s/mem.%03d", MEM_DIR, seg);
    }
    return s_path;
}

/* ------------------------------------------------------------------------ */
/* writer: runs only in usb_mem_task, holding s_lock                         */
/* ------------------------------------------------------------------------ */

static int store_evnt_locked(ledger_evnt_t *e);

/* Append one 128-byte record to the current segment.  Caller holds s_lock. */
static int append_locked(const void *rec)
{
    errno = 0;
    FILE *f = fopen(seg_path(s_seg), "ab");
    if (!f) {
        ESP_LOGE(TAG, "  fopen %s failed errno %d", s_path, errno);
        return -3;
    }
    errno = 0;
    size_t n = fwrite(rec, LEDGER_REC_SIZE, 1, f);
    if (n != 1) {
        ESP_LOGE(TAG, "  fwrite failed (%u) errno %d", (unsigned)n, errno);
        fclose(f);
        return -4;
    }
    fflush(f);
    fclose(f);
    s_seg_bytes += LEDGER_REC_SIZE;
    return 0;
}

/* Start mem.001 (or the next one) with a MOUNT record carrying LF_SEGMENT: a
 * segment boundary is a fact worth recording, not something a reader should
 * have to infer from file names. */
static int seg_switch_locked(void)
{
    s_seg++;
    s_seg_bytes = 0;
    mkdir(MEM_DIR, 0777);                     /* EEXIST is the normal case */

    ledger_evnt_t e;
    memset(&e, 0, sizeof(e));
    e.unit      = (uint8_t)s_unit;
    e.kind      = LK_MOUNT;
    e.flags     = LF_SEGMENT;
    e.sev       = 1;
    e.window_ms = 0;

    ESP_LOGW(TAG, "segment full, continuing in %s", seg_path(s_seg));
    return store_evnt_locked(&e);
}

/* Caller holds s_lock.  Segments are cut by size here, and only here. */
static int write_rec_locked(const void *rec)
{
    if (s_seg_bytes + LEDGER_REC_SIZE > SEG_BYTES) {
        int rc = seg_switch_locked();
        if (rc != 0) return rc;
    }
    return append_locked(rec);
}

/* The chain advances only if the bytes reached the stick: a seq burned on a lost
 * record is a hole no reader can tell from a deletion. */
static int store_cell_locked(const mem_cell_t *in)
{
    mem_cell_t w = *in;
    uint8_t    next[LEDGER_CHAIN_LEN];

    ledger_cell_seal(&w);
    ledger_chain_step(s_chain, s_seq, w.crc, next);

    int rc = write_rec_locked(&w);
    if (rc != 0) return rc;

    memcpy(s_chain, next, sizeof(next));
    s_seq++;
    s_unit = (char)w.unit;
    return 0;
}

static int store_evnt_locked(ledger_evnt_t *e)
{
    ledger_evnt_t w = *e;
    uint8_t       next[LEDGER_CHAIN_LEN];

    /* Position is truth.  Two producers cannot agree on a seq, and this is the
     * only place that knows where the record actually lands. */
    w.seq = s_seq;
    memset(w.chain, 0, sizeof(w.chain));
    ledger_evnt_seal(&w);                     /* CRC over the header, 0..63 */
    ledger_chain_step(s_chain, s_seq, w.crc, next);

    memcpy(w.chain, next, sizeof(next));
    int rc = write_rec_locked(&w);
    if (rc != 0) return rc;

    memcpy(s_chain, next, sizeof(next));
    s_seq++;
    return 0;
}

/* ------------------------------------------------------------------------ */
/* replay: the stick is the record of truth                                 */
/* ------------------------------------------------------------------------ */

static void cell_consider(const mem_cell_t *c)
{
    s_ncells++;

    /* errf <= 0 means the cell never produced a verdict; it cannot be "the best
     * memory" because there is nothing to be best at. */
    if (c->errf > 0.0f && (s_best.errf <= 0.0f || c->errf < s_best.errf)) {
        s_best = *c;
    }
    /* Tail = where the sweep got to.  A tie on (run, phase) goes to the later
     * record: that one is the one that actually ran. */
    if (!s_have_tail || c->run > s_tail.run ||
        (c->run == s_tail.run && c->phase >= s_tail.phase)) {
        s_tail      = *c;
        s_have_tail = true;
    }
}

static void hex32(const uint8_t *p, char *out)
{
    static const char d[] = "0123456789abcdef";

    for (int i = 0; i < LEDGER_CHAIN_LEN; i++) {
        out[2 * i]     = d[p[i] >> 4];
        out[2 * i + 1] = d[p[i] & 0x0f];
    }
    out[2 * LEDGER_CHAIN_LEN] = 0;
}

/* A broken chain is the one finding that must survive the power cycle: the UART
 * line dies with the next reset, the record does not.  Written once per boot,
 * because the break stays on disk and re-marking it every scan would grow the
 * file by one record per scan forever. */
static void mark_chain_fail(void)
{
    static bool marked;

    if (marked || !s_chain_fail) return;
    marked = true;

    ledger_evnt_t bad;
    memset(&bad, 0, sizeof(bad));
    bad.unit = (uint8_t)s_unit;
    bad.kind = LK_CHAIN_FAIL;
    bad.sev  = 3;
    bad.deg  = (uint8_t)(s_chain_fail > 255 ? 255 : s_chain_fail);
    usb_mem_event(&bad);
}

/* One pass over every segment, in order.  The same bytes feed the count, the
 * best cell, the tail cell, the KNWL list and the chain: reading the file twice
 * would let a writer slip between the reads and split the history in half.
 * Caller holds s_lock. */
static void scan_locked(void)
{
    long nrec = 0, ndead = 0, nknwl_drop = 0;

    memset(s_chain, 0, sizeof(s_chain));
    memset(&s_best, 0, sizeof(s_best));
    memset(&s_tail, 0, sizeof(s_tail));
    s_seq        = 0;
    s_ncells     = 0;
    s_nknwl      = 0;
    s_have_tail  = false;
    s_chain_fail = 0;
    s_seg        = 0;
    s_seg_bytes  = 0;

    for (int seg = 0; seg < 1000; seg++) {
        FILE *f = fopen(seg_path(seg), "rb");
        if (!f) break;                       /* no gaps between segments */

        fseek(f, 0, SEEK_END);
        long size = ftell(f);
        fseek(f, 0, SEEK_SET);
        s_seg       = seg;
        s_seg_bytes = size;

        uint8_t buf[LEDGER_REC_SIZE];
        while (fread(buf, 1, sizeof(buf), f) == sizeof(buf)) {
            const mem_cell_t    *c = (const mem_cell_t *)buf;
            const ledger_evnt_t *e = (const ledger_evnt_t *)buf;
            const ledger_knwl_t *k = (const ledger_knwl_t *)buf;
            uint8_t              next[LEDGER_CHAIN_LEN];

            if (ledger_cell_ok(c)) {
                /* CELL has no chain field, so its own CRC is what binds it to
                 * its position: edit a byte and the records after it stop
                 * lining up. */
                ledger_chain_step(s_chain, s_seq, c->crc, next);
                cell_consider(c);
            } else if (ledger_evnt_ok(e)) {
                ledger_chain_step(s_chain, s_seq, e->crc, next);
                if (memcmp(e->chain, next, sizeof(next)) != 0) {
                    s_chain_fail++;
                    ESP_LOGW(TAG, "chain break at record %llu (kind %u)",
                             (unsigned long long)s_seq, (unsigned)e->kind);
                }
                if (e->seq != s_seq) {
                    s_chain_fail++;
                    ESP_LOGW(TAG, "record at %llu says seq %llu",
                             (unsigned long long)s_seq, (unsigned long long)e->seq);
                }
            } else if (ledger_knwl_ok(k, 0, 0) != LEDGER_KNWL_INVALID) {
                ledger_chain_step(s_chain, s_seq, k->crc, next);
                if (s_nknwl < KNWL_MAX) {
                    s_knwl[s_nknwl++] = *k;
                } else {
                    nknwl_drop++;
                }
            } else {
                ndead++;
                continue;                    /* a dead slot burns no seq */
            }
            memcpy(s_chain, next, sizeof(next));
            s_seq++;
            nrec++;
        }
        if (size % LEDGER_REC_SIZE) {
            ESP_LOGW(TAG, "%s: %ld trailing bytes (torn write)",
                     s_path, size % LEDGER_REC_SIZE);
        }
        fclose(f);
    }
    s_scanned = true;

    char h[2 * LEDGER_CHAIN_LEN + 1];
    hex32(s_chain, h);

    bool same = s_ann_valid && s_ann_seq == s_seq &&
                memcmp(s_ann_chain, s_chain, sizeof(s_chain)) == 0;
    if (!same) {
        s_ann_valid = true;
        s_ann_seq   = s_seq;
        memcpy(s_ann_chain, s_chain, sizeof(s_chain));
        ESP_LOGI(TAG, "ledger: %ld records, seq %llu, chain %s",
                 nrec, (unsigned long long)s_seq, h);
        if (s_have_tail) {
            ESP_LOGI(TAG, "ledger: %d cells, tail run %u ph %u T %u boots %u",
                     s_ncells, s_tail.run, s_tail.phase, s_tail.T, s_tail.boots);
        }
    } else {
        ESP_LOGD(TAG, "ledger: seq %llu, chain %s (already announced)",
                 (unsigned long long)s_seq, h);
    }
    if (ndead) {
        ESP_LOGW(TAG, "ledger: %ld dead slots skipped", ndead);
    }
    if (s_chain_fail) {
        ESP_LOGW(TAG, "ledger: %ld chain checks failed", s_chain_fail);
    }
    if (nknwl_drop) {
        ESP_LOGW(TAG, "ledger: %ld KNWL beyond the %d-slot buffer dropped",
                 nknwl_drop, KNWL_MAX);
    }
}

/* ------------------------------------------------------------------------ */
/* mount / unmount                                                          */
/* ------------------------------------------------------------------------ */

/* Runs in the MSC driver's own context: only ever post to the queue here.
 * Installing the device from inside this callback deadlocks. */
static void msc_cb(const msc_host_event_t *ev, void *arg)
{
    (void)arg;
    um_evt_t m = { .id = UM_DISC, .addr = 0 };

    if (ev->event == MSC_DEVICE_CONNECTED) {
        m.id   = UM_CONN;
        m.addr = ev->device.address;
        ESP_LOGI(TAG, "stick connected (usb addr %d)", m.addr);
    } else {
        ESP_LOGW(TAG, "stick removed");
    }
    xQueueSend(s_q, &m, 0);
}

/* ------------------------------------------------------------------------ */
/* S2-01 probe (build-s2-usbprobe only)                                     */
/* ------------------------------------------------------------------------ */
#if CONFIG_BENCH_S2_PROBE
#define S2_DIR  MNT_PATH "/s2"
#define S2_FILE S2_DIR "/probe.bin"

/* Name the filesystem in sector 0.  A failed mount collapses every cause into
 * one error code -- exFAT (which this FatFs cannot read), a card without a
 * partition table, and a reader that never answered all look alike from
 * esp_vfs_fat.  The signatures at 0x36 and 0x52 separate them without writing
 * a byte. */
static void s2_print_fs_signature(msc_host_device_handle_t dev)
{
    static uint8_t sec[512];
    char oem[9] = {0}, sig36[9] = {0}, sig52[9] = {0};
    esp_err_t err;

    /* The public call is deprecated in favour of esp_private's
     * scsi_cmd_read10; it is still the documented way to read sector 0
     * outside a live filesystem, and the warning is silenced right here so it
     * does not hide a new one elsewhere.  Safe here: no mount is registered
     * on this path. */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdeprecated-declarations"
    err = msc_host_read_sector(dev, 0, sec, sizeof(sec));
#pragma GCC diagnostic pop

    if (err != ESP_OK) {
        ESP_LOGE(TAG, "[S2-01] read sector 0: %s", esp_err_to_name(err));
        return;
    }
    memcpy(oem,   sec + 0x03, 8);   /* OEM name, e.g. 'MSDOS5.0' */
    memcpy(sig36, sec + 0x36, 8);   /* exFAT 'EXFAT   ' / FAT12/16 'FAT     ' */
    memcpy(sig52, sec + 0x52, 8);   /* FAT32 'FAT32   ' */

    ESP_LOGI(TAG, "[S2-01] sector0: oem='%s' sig@0x36='%s' sig@0x52='%s' "
             "bytes_per_sec=%u sec_per_clus=%u", oem, sig36, sig52,
             (unsigned)(sec[11] | (sec[12] << 8)), (unsigned)sec[13]);
}

/* Why a mount failed, in the board's own words. */
static void s2_describe(msc_host_device_handle_t dev, esp_err_t mount_err)
{
    msc_host_device_info_t info;

    ESP_LOGE(TAG, "[S2-01] mount failed: vfs=%s", esp_err_to_name(mount_err));

    if (msc_host_get_device_info(dev, &info) != ESP_OK) {
        ESP_LOGE(TAG, "[S2-01] device_info: failed");
    } else {
        ESP_LOGE(TAG, "[S2-01] msc: vid=0x%04x pid=0x%04x sectors=%lu "
                 "sector_size=%lu bytes=%llu",
                 (unsigned)info.idVendor, (unsigned)info.idProduct,
                 (unsigned long)info.sector_count,
                 (unsigned long)info.sector_size,
                 (unsigned long long)info.sector_count *
                 (unsigned long long)info.sector_size);
    }
    s2_print_fs_signature(dev);
}

/* One 4 KB round trip, with both digests printed whether it passes or not:
 * "PASS" alone is not evidence, and a digest pair is what a later reader can
 * re-check against the file on the card. */
static void s2_probe_run(void)
{
    static uint8_t want[S2_PROBE_LEN], got[S2_PROBE_LEN];
    char    hw[65] = {0}, hg[65] = {0};
    uint64_t total = 0, freeb = 0;
    size_t  nw = 0, nr = 0, off = 0;
    esp_err_t ferr;
    FILE   *f;

    s2_probe_fill(want, sizeof(want));

    ferr = esp_vfs_fat_info(MNT_PATH, &total, &freeb);
    ESP_LOGI(TAG, "[S2-01] fs: rc=%s total=%llu B free=%llu B",
             esp_err_to_name(ferr), (unsigned long long)total,
             (unsigned long long)freeb);

    mkdir(S2_DIR, 0777);
    f = fopen(S2_FILE, "wb");
    if (!f) {
        ESP_LOGE(TAG, "[S2-01] RESULT: FAIL open(wb) errno=%d", errno);
        return;
    }
    nw = fwrite(want, 1, sizeof(want), f);
    int wrc = fclose(f);
    ESP_LOGI(TAG, "[S2-01] wrote %u B close_rc=%d", (unsigned)nw, wrc);

    f = fopen(S2_FILE, "rb");
    if (!f) {
        ESP_LOGE(TAG, "[S2-01] RESULT: FAIL open(rb) errno=%d", errno);
        return;
    }
    nr = fread(got, 1, sizeof(got), f);
    fclose(f);

    s2_probe_sha256_hex(want, sizeof(want), hw);
    s2_probe_sha256_hex(got, sizeof(got), hg);
    ESP_LOGI(TAG, "[S2-01] read back %u B want_sha=%s got_sha=%s",
             (unsigned)nr, hw, hg);

    if (nw == sizeof(want) && nr == sizeof(got) &&
        s2_probe_same(want, got, sizeof(got), &off)) {
        ESP_LOGI(TAG, "[S2-01] RESULT: PASS");
    } else {
        ESP_LOGE(TAG, "[S2-01] RESULT: FAIL wrote=%u read=%u first_diff=%u",
                 (unsigned)nw, (unsigned)nr, (unsigned)off);
    }
}
#endif /* CONFIG_BENCH_S2_PROBE */

static esp_err_t mount_stick(uint8_t addr, msc_host_device_handle_t *dev, msc_host_vfs_handle_t *vfs)
{
    esp_err_t err = msc_host_install_device(addr, dev);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "install_device: %s", esp_err_to_name(err));
        return err;
    }
    /* Never format: this is the only copy of the memory.  A stick the ESP
     * cannot read is one an operator must fix on a PC, not one we wipe. */
    const esp_vfs_fat_mount_config_t mc = {
        .format_if_mount_failed = false,
        .max_files = 4,
        .allocation_unit_size = 8192,
    };
    err = msc_host_vfs_register(*dev, MNT_PATH, &mc, vfs);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "vfs_register: %s (is it FAT32?)", esp_err_to_name(err));
#if CONFIG_BENCH_S2_PROBE
        s2_describe(*dev, err);
#endif
        msc_host_uninstall_device(*dev);
        *dev = NULL;
        return err;
    }
    mkdir(MEM_DIR, 0777);
    return ESP_OK;
}

static void usb_mem_task(void *arg)
{
    (void)arg;
    const usb_host_config_t host_config = { .intr_flags = ESP_INTR_FLAG_LEVEL1 };
    ESP_ERROR_CHECK(usb_host_install(&host_config));

    const msc_host_driver_config_t msc_config = {
        .create_backround_task = true,
        /* Above the engines (6): they never yield, so anything lower is starved
         * outright and a transfer can never complete. */
        .task_priority = 7,
        .stack_size = 4096,
        .callback = msc_cb,
    };
    ESP_ERROR_CHECK(msc_host_install(&msc_config));
    ESP_LOGI(TAG, "host up, waiting for a stick on the OTG port");

    msc_host_device_handle_t dev = NULL;
    msc_host_vfs_handle_t    vfs = NULL;

    for (;;) {
        uint32_t flags = 0;
        usb_host_lib_handle_events(pdMS_TO_TICKS(20), &flags);
        if (flags & USB_HOST_LIB_EVENT_FLAGS_NO_CLIENTS) {
            usb_host_device_free_all();
        }

        /* One record per pass, so a burst cannot starve the host event pump.
         * This is the only place that writes to the stick: if a store wedges,
         * this task dies and the sweep carries on. */
        if (s_mounted) {
            um_item_t it;
            if (xQueueReceive(s_tx_q, &it, 0) == pdTRUE) {
                xSemaphoreTake(s_lock, portMAX_DELAY);
                int rc = (it.tag == TAG_CELL) ? store_cell_locked(&it.u.c)
                                              : store_evnt_locked(&it.u.e);
                xSemaphoreGive(s_lock);

                if (rc == 0 && it.tag == TAG_CELL) {
                    s_ncells++;
                    ESP_LOGI(TAG, "remembered run %u ph %u T=%u errf=%.4f (%d total)",
                             it.u.c.run, it.u.c.phase, it.u.c.T, it.u.c.errf, s_ncells);
                } else if (rc != 0) {
                    ESP_LOGE(TAG, "write failed (%d): record not on the stick", rc);
                }
            }
        }

        /* Instrumentation: a wedged usbmem task is otherwise invisible from the
         * sweep's log -- the sweep keeps printing while the lane is dead.  The
         * first iterations are logged unconditionally, because the interesting
         * failure is "the loop never ran a second time". */
        static uint32_t iters;
        iters++;
        if (iters <= 12u || (iters % 300u) == 0u) {
            ESP_LOGI(TAG, "loop %u mounted=%d cells=%d q=%u", (unsigned)iters,
                     (int)s_mounted, s_ncells, (unsigned)uxQueueMessagesWaiting(s_tx_q));
        }

        um_evt_t m;
        if (xQueueReceive(s_q, &m, 0) != pdTRUE) continue;

        if (m.id == UM_CONN && dev == NULL) {
            if (mount_stick(m.addr, &dev, &vfs) == ESP_OK) {
                xSemaphoreTake(s_lock, portMAX_DELAY);
                scan_locked();
                int        n    = s_ncells;
                bool       have = s_best.errf > 0.0f;
                mem_cell_t b    = s_best;
                uint8_t    unit = (uint8_t)s_unit;
                xSemaphoreGive(s_lock);

                s_mounted = true;
                s_ready   = true;
                ESP_LOGI(TAG, "mounted %s: %d cells remembered", MNT_PATH, n);
#if CONFIG_BENCH_S2_PROBE
                /* Before the ledger claims the stick: a probe failure should
                 * leave the mount record behind it, not vanish with it. */
                s2_probe_run();
#endif
                if (have) {
                    ESP_LOGI(TAG, "sharpest memory: run %u ph %u T=%u errf=%.4f "
                             "cut=[%.2f %.2f %.2f %.2f %.2f %.2f]",
                             b.run, b.phase, b.T, b.errf,
                             b.cut[0], b.cut[1], b.cut[2], b.cut[3], b.cut[4], b.cut[5]);
                }

                /* Claim the stick in the ledger: the only record of when a
                 * machine took it over, which is what lets an anomaly in the
                 * campaign be matched to a replug. */
                ledger_evnt_t me;
                memset(&me, 0, sizeof(me));
                me.unit = unit;
                me.kind = LK_MOUNT;
                me.sev  = 1;
                usb_mem_event(&me);
                mark_chain_fail();
            }
        } else if (m.id == UM_DISC && dev != NULL) {
            s_mounted = false;
            s_ready   = false;
            xSemaphoreTake(s_lock, portMAX_DELAY);
            msc_host_vfs_unregister(vfs);
            msc_host_uninstall_device(dev);
            xSemaphoreGive(s_lock);
            dev = NULL;
            vfs = NULL;
            /* Records queued for a stick that is already gone are not its to
             * remember: drop them rather than writing them to the next stick. */
            um_item_t drop;
            while (xQueueReceive(s_tx_q, &drop, 0) == pdTRUE) { }
            ESP_LOGW(TAG, "memory offline; NVS keeps its copy, the stick decides");
        }
    }
}

/* ------------------------------------------------------------------------ */
/* public API                                                               */
/* ------------------------------------------------------------------------ */

static int tx_push(uint8_t tag, const void *rec, size_t n)
{
    um_item_t it;

    memset(&it, 0, sizeof(it));
    it.tag = tag;
    memcpy(tag == TAG_CELL ? (void *)&it.u.c : (void *)&it.u.e, rec, n);
    return (xQueueSend(s_tx_q, &it, 0) == pdTRUE) ? 0 : -2;
}

int usb_mem_init(void)
{
    if (s_q) return 0;
    s_q    = xQueueCreate(4, sizeof(um_evt_t));
    s_tx_q = xQueueCreate(TX_DEPTH, sizeof(um_item_t));
    s_lock = xSemaphoreCreateMutex();
    if (!s_q || !s_tx_q || !s_lock) return -1;
    /* 6 KB: the store path goes through newlib stdio and the FAT layer, which
     * is deeper than the event pump this task used to do alone.  Priority 7 for
     * the same reason as the MSC task: the engines run at 6 and never yield. */
    if (xTaskCreate(usb_mem_task, "usbmem", 6144, NULL, 7, NULL) != pdPASS) return -2;
    return 0;
}

bool usb_mem_wait_ready(uint32_t ms)
{
    for (uint32_t t = 0; t < ms && !s_ready; t += 50) {
        vTaskDelay(pdMS_TO_TICKS(50));
    }
    return s_ready;
}

int usb_mem_save(const mem_cell_t *c)
{
    if (!s_mounted || !s_tx_q) {
        ESP_LOGW(TAG, "cell ph %u: lane not up (mounted=%d), kept in NVS only",
                 (unsigned)c->phase, (int)s_mounted);
        return -1;
    }

    /* Magic and CRC are not filled here: the writer does it, in the same step
     * that puts the record in the chain.  Hand it over and return -- the sweep
     * never makes a filesystem call, so a stick that stops answering costs one
     * queued cell instead of a stalled phase.  Non-blocking on purpose: a full
     * queue means the stick is already behind, and waiting here would be the
     * stall we are avoiding. */
    int rc = tx_push(TAG_CELL, c, sizeof(*c));
    if (rc != 0) {
        ESP_LOGE(TAG, "cell ph %u: queue full, lost", (unsigned)c->phase);
        return rc;
    }
    ESP_LOGI(TAG, "queued ph %u", (unsigned)c->phase);
    return 0;
}

int usb_mem_event(const ledger_evnt_t *e)
{
    if (!s_mounted || !s_tx_q) return -1;

    int rc = tx_push(TAG_EVNT, e, sizeof(*e));
    if (rc == -2) {
        /* An event lost here is a hole in a story someone will later read as
         * complete, so it is counted, not swallowed. */
        s_evdrop++;
        if ((s_evdrop % 64) == 1) {
            ESP_LOGW(TAG, "%ld events dropped, queue full", s_evdrop);
        }
    }
    return rc;
}

long usb_mem_evdrop(void)
{
    return s_evdrop;
}

int usb_mem_tail(mem_cell_t *out)
{
    if (!s_mounted) return -1;
    if (xSemaphoreTake(s_lock, pdMS_TO_TICKS(2000)) != pdTRUE) return -2;

    scan_locked();
    bool have = s_have_tail;
    if (have && out) *out = s_tail;
    int n = s_ncells;
    mark_chain_fail();
    xSemaphoreGive(s_lock);
    return have ? n : -3;
}

int usb_mem_chain(uint8_t out[LEDGER_CHAIN_LEN])
{
    if (!out) return -1;
    if (!s_mounted) {
        memset(out, 0, LEDGER_CHAIN_LEN);
        return -1;
    }
    if (xSemaphoreTake(s_lock, pdMS_TO_TICKS(2000)) != pdTRUE) return -2;

    /* Replay instead of returning the running copy: this number is compared
     * byte for byte against the host's reader, so it has to be derived from the
     * bytes that are actually on the stick. */
    scan_locked();
    memcpy(out, s_chain, LEDGER_CHAIN_LEN);
    mark_chain_fail();
    xSemaphoreGive(s_lock);
    return 0;
}

int usb_mem_knwl_read(ledger_knwl_t *out, int max)
{
    if (!s_mounted) return -1;
    if (!out || max <= 0) return 0;
    if (xSemaphoreTake(s_lock, pdMS_TO_TICKS(2000)) != pdTRUE) return -2;

    scan_locked();
    int n = (s_nknwl < max) ? s_nknwl : max;
    memcpy(out, s_knwl, (size_t)n * sizeof(*out));
    xSemaphoreGive(s_lock);
    return n;
}

int usb_mem_recall(mem_cell_t *out)
{
    if (!s_mounted) return -1;
    if (xSemaphoreTake(s_lock, pdMS_TO_TICKS(2000)) != pdTRUE) return -2;

    scan_locked();
    bool have = s_best.errf > 0.0f;
    if (have && out) *out = s_best;
    int n = s_ncells;
    xSemaphoreGive(s_lock);
    return have ? n : -3;
}

int usb_mem_count(void)
{
    return s_scanned ? s_ncells : -1;
}

bool usb_mem_ready(void)
{
    return s_ready;
}
