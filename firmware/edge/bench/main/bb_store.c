/* bb_store -- see bb_store.h.  This file does touch esp-idf (VFS, FatFs). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include <sys/stat.h>

#include "esp_log.h"
#include "esp_timer.h"

#include "bb_store.h"
#include "ledger.h"

static const char *TAG = "bb";

#define BB_DIR      "/usb/s2/bb"
#define BB_FILE     BB_DIR "/bb.bin"
#define BB_STATE_A  BB_DIR "/state.a"
#define BB_STATE_B  BB_DIR "/state.b"
#define BB_STATE_MAGIC 0x31534242u   /* 'BBS1' */
#define BB_RING        16
#define BB_STATE_LEN   (4 + 8 + 32 + 4 + 8 + 4 + 4 * BB_RING + 4)

typedef struct {
    uint64_t seq;          /* next record to write */
    uint8_t  head[32];     /* rec_hash of the last record */
    uint32_t boot;
    uint64_t file_bytes;   /* committed length of bb.bin */
    uint32_t ring[BB_RING];/* the last BB_RING msg_ids written */
    uint32_t ring_n;
    int      valid;
} st_t;

static st_t s_st;
/* S2-11: payload digest per ring slot, RAM only -- the state slot is already
 * fixed-size and a digest there would mean a new magic and a migration.  A id
 * that came from the persisted ring therefore has digest 0 ("unknown"), which
 * bb_msg_rule() treats as a resend. */
static uint32_t s_ring_dig[BB_RING];

/* ---- record offsets, so "read seq N" does not mean "walk the whole file" ----
 *
 * S2-06 measured it on the S2-03 build: fetching the LAST record (seq 4857)
 * took 6.8 s while fetching seq 0 took 0.05 s, because every dump started at
 * offset 0 and walked 1.1 MB of variable-length records.  Repairing a lossy
 * dump means many one-record requests, so that cost lands on every hole.
 *
 * bb.bin never moves a record once written, so one pass that remembers where
 * each record starts turns every later request into a seek.  The index is a
 * cache, not a source of truth: it is built from the file, only the prefix it
 * could verify is kept, and any mismatch drops it back to scanning. */
static uint32_t *s_idx;         /* s_idx[i] = byte offset of record i */
static uint32_t  s_idx_n;       /* entries proven so far */
static uint32_t  s_idx_cap;
static int       s_idx_tried;   /* a build was attempted since the last drop */
#define BB_IDX_MAX 16384u       /* 64 KB of offsets; beyond that, scan */

static void idx_drop(void)
{
    free(s_idx);
    s_idx = NULL;
    s_idx_n = 0;
    s_idx_cap = 0;
    s_idx_tried = 0;
}

static int idx_reserve(uint32_t need)
{
    uint32_t cap;
    uint32_t *p;

    /* The first call has s_idx == NULL and s_idx_cap == 0: the size check alone
     * would say "512 is enough" and return without allocating, and the caller
     * would then write through a NULL pointer (S2-06: StoreProhibited panic the
     * moment the first dump request arrived).  Allocation is the condition. */
    if (s_idx != NULL && s_idx_cap >= need) {
        return 0;
    }
    cap = s_idx_cap ? s_idx_cap : 512u;
    while (cap < need) {
        cap *= 2u;
    }
    if (cap > BB_IDX_MAX) {
        cap = BB_IDX_MAX;
    }
    if (cap < need) {
        return -1;
    }
    p = realloc(s_idx, cap * sizeof(uint32_t));
    if (p == NULL) {
        return -1;
    }
    s_idx = p;
    s_idx_cap = cap;
    return 0;
}

/* Header-only walk.  One sequential pass, no seek per record: measured on the
 * board, a walk that fseek()s to every header did not finish a 4,859-record
 * file in 100 s (S2-06 first attempt), while the sequential walk this replaces
 * the dump with takes ~7 s for the same 1.1 MB.  The first record that does not
 * match the sidecar's seq stops the walk; a prefix index is still useful. */
static void idx_build(void)
{
    FILE *f = fopen(BB_FILE, "rb");
    static uint8_t body[BB_MAX_PAYLOAD];   /* read only to advance the file */
    uint8_t hdr[BB_HDR_LEN];
    long off = 0;
    uint32_t i = 0;
    int64_t t0 = esp_timer_get_time();

    s_idx_n = 0;
    s_idx_tried = 1;
    if (f == NULL) {
        idx_drop();
        return;
    }
    for (;;) {
        if (fread(hdr, 1, sizeof(hdr), f) != sizeof(hdr)) {
            break;
        }
        if (bb_get_u32(hdr + BB_O_MAGIC) != BB_MAGIC) {
            break;
        }
        uint32_t plen = bb_get_u32(hdr + BB_O_PLEN);

        if (plen > BB_MAX_PAYLOAD) {
            break;
        }
        if (fread(body, 1, plen, f) != plen) {
            break;
        }
        if (bb_get_u64(hdr + BB_O_SEQ) != i) {
            break;
        }
        if (idx_reserve(i + 1) != 0) {
            break;              /* no room: keep what was proven */
        }
        s_idx[i] = (uint32_t)off;
        i++;
        if (off + (long)BB_HDR_LEN + (long)plen > 0xFFFFFFFFL) {
            break;              /* offsets are u32; a >4 GB file scans instead */
        }
        off += BB_HDR_LEN + (long)plen;
    }
    fclose(f);
    s_idx_n = i;
    ESP_LOGI(TAG, "index: %lu records in %lld ms (next seq %llu)",
             (unsigned long)i,
             (long long)((esp_timer_get_time() - t0) / 1000),
             (unsigned long long)s_st.seq);
}


static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

static void put64(uint8_t *p, uint64_t v)
{
    for (int i = 0; i < 8; i++) {
        p[i] = (uint8_t)(v >> (8 * i));
    }
}

static int state_parse(const char *path, st_t *out)
{
    uint8_t b[BB_STATE_LEN];
    FILE *f = fopen(path, "rb");

    if (f == NULL) {
        return -1;
    }
    size_t n = fread(b, 1, sizeof(b), f);

    fclose(f);
    if (n != sizeof(b) || bb_get_u32(b) != BB_STATE_MAGIC) {
        return -1;
    }
    if (ledger_crc(b, BB_STATE_LEN - 4) != bb_get_u32(b + BB_STATE_LEN - 4)) {
        return -1;
    }
    out->seq = bb_get_u64(b + 4);
    memcpy(out->head, b + 12, 32);
    out->boot = bb_get_u32(b + 44);
    out->file_bytes = bb_get_u64(b + 48);
    out->ring_n = bb_get_u32(b + 56);
    if (out->ring_n > BB_RING) {
        out->ring_n = 0;
    }
    for (uint32_t i = 0; i < out->ring_n; i++) {
        out->ring[i] = bb_get_u32(b + 60 + 4 * i);
    }
    out->valid = 1;
    return 0;
}

/* Two slots, alternating.  Writing slot B never touches slot A, so a power cut
 * during a state write can only damage the copy being written; the other one
 * is still there and the boot picks the valid copy with the larger seq.
 *
 * This replaces "write tmp, rename over": rename() is not usable on this
 * FatFs build, and failing back to an in-place overwrite is exactly what lost
 * the msg_id ring after a power cut (cases.md 案 14). */
static int s_state_slot;      /* 0 -> next write goes to A */

static int state_read(void)
{
    st_t a, b;
    int oka = (state_parse(BB_STATE_A, &a) == 0);
    int okb = (state_parse(BB_STATE_B, &b) == 0);

    if (!oka && !okb) {
        return -1;
    }
    if (oka && (!okb || a.seq >= b.seq)) {
        s_st = a;
        s_state_slot = 1;      /* next write goes to B */
    } else {
        s_st = b;
        s_state_slot = 0;
    }
    return 0;
}

static int state_write(void)
{
    uint8_t b[BB_STATE_LEN];
    const char *path = s_state_slot ? BB_STATE_B : BB_STATE_A;

    memset(b, 0, sizeof(b));
    put32(b, BB_STATE_MAGIC);
    put64(b + 4, s_st.seq);
    memcpy(b + 12, s_st.head, 32);
    put32(b + 44, s_st.boot);
    put64(b + 48, s_st.file_bytes);
    put32(b + 56, s_st.ring_n);
    for (uint32_t i = 0; i < s_st.ring_n && i < BB_RING; i++) {
        put32(b + 60 + 4 * i, s_st.ring[i]);
    }
    put32(b + BB_STATE_LEN - 4, ledger_crc(b, BB_STATE_LEN - 4));

    FILE *f = fopen(path, "wb");

    if (f == NULL) {
        return -1;
    }
    size_t n = fwrite(b, 1, sizeof(b), f);
    int rc = fclose(f);
    if (n != sizeof(b) || rc != 0) {
        return -1;
    }
    s_state_slot = !s_state_slot;
    return 0;
}

/* Walk the file and rebuild seq/head from what is actually there.  Only used
 * when the sidecar is missing or unreadable (first boot, or a torn sidecar). */
static int scan_file(void)
{
    FILE *f = fopen(BB_FILE, "rb");

    if (f == NULL) {
        s_st.seq = 0;
        memset(s_st.head, 0, 32);
        s_st.file_bytes = 0;
        s_st.ring_n = 0;
        return 0;
    }

    uint8_t hdr[BB_HDR_LEN];
    uint8_t payload[BB_MAX_PAYLOAD];
    uint64_t seq = 0;
    uint8_t head[32] = {0};
    uint64_t bytes = 0;
    int n = 0;

    for (;;) {
        size_t got = fread(hdr, 1, sizeof(hdr), f);

        if (got != sizeof(hdr)) {
            break;
        }
        if (bb_get_u32(hdr + BB_O_MAGIC) != BB_MAGIC) {
            break;
        }
        uint32_t plen = bb_get_u32(hdr + BB_O_PLEN);

        if (plen > BB_MAX_PAYLOAD) {
            break;
        }
        if (fread(payload, 1, plen, f) != plen) {
            break;
        }
        /* Rebuild the CRC over header[0..104) + payload and demand it matches;
         * a torn record ends the walk. */
        {
            static uint8_t body[BB_O_CRC + BB_MAX_PAYLOAD];

            memcpy(body, hdr, BB_O_CRC);
            memcpy(body + BB_O_CRC, payload, plen);
            if (ledger_crc(body, BB_O_CRC + plen) !=
                bb_get_u32(hdr + BB_O_CRC)) {
                break;
            }
            uint8_t digest[32];
            ledger_sha256(body, BB_O_CRC + plen, digest);
            uint8_t cat[32 + 8 + 32];

            memcpy(cat, head, 32);
            put64(cat + 32, bb_get_u64(hdr + BB_O_SEQ));
            memcpy(cat + 40, digest, 32);
            ledger_sha256(cat, sizeof(cat), head);
        }
        if (bb_get_u64(hdr + BB_O_SEQ) != seq) {
            break;      /* out of order: stop trusting the tail */
        }
        seq++;
        bytes += BB_HDR_LEN + plen;
        n++;
    }
    fclose(f);

    s_st.seq = seq;
    memcpy(s_st.head, head, 32);
    s_st.file_bytes = bytes;
    s_st.ring_n = 0;      /* the sidecar is gone, so the recent ids are too */
    ESP_LOGI(TAG, "scanned %s: %d records, seq %llu, %llu bytes", BB_FILE, n,
             (unsigned long long)seq, (unsigned long long)bytes);
    return n >= 0 ? 0 : -1;
}

int bb_store_ready(void)
{
    struct stat st;

    return (stat(BB_FILE, &st) == 0) || (stat(BB_DIR, &st) == 0);
}

int bb_store_init(uint64_t now_ms)
{
    mkdir("/usb/s2", 0777);
    mkdir(BB_DIR, 0777);

    s_st.valid = 0;
    if (state_read() != 0) {
        scan_file();
        s_st.boot = 1;
        s_st.valid = 1;
    } else {
        s_st.boot++;
    }

    /* Drop a record that was cut short by the last power cut. */
    struct stat st;

    if (stat(BB_FILE, &st) == 0 && (uint64_t)st.st_size > s_st.file_bytes) {
        ESP_LOGW(TAG, "truncating %llu -> %llu bytes (torn tail)",
                 (unsigned long long)st.st_size,
                 (unsigned long long)s_st.file_bytes);
        truncate(BB_FILE, (off_t)s_st.file_bytes);
    }

    if (state_write() != 0) {
        ESP_LOGE(TAG, "cannot write the state slot");
        return -1;
    }

    /* The boot record: after a reboot the reader can see that the chain
     * continued rather than that a record went missing. */
    long seq = bb_store_append(BB_SRC_SYS, BB_KIND_BOOT, 0, NULL, 0, now_ms, 0);

    ESP_LOGI(TAG, "bb store up: boot %u, next seq %llu, %llu bytes, boot record seq %ld",
             (unsigned)s_st.boot, (unsigned long long)s_st.seq,
             (unsigned long long)s_st.file_bytes, seq);
    return seq >= 0 ? 0 : -1;
}
static void ring_push(uint32_t msg_id, uint32_t digest)
{
    if (s_st.ring_n < BB_RING) {
        s_st.ring[s_st.ring_n] = msg_id;
        s_ring_dig[s_st.ring_n] = digest;
        s_st.ring_n++;
    } else {
        memmove(&s_st.ring[0], &s_st.ring[1],
                (BB_RING - 1) * sizeof(s_st.ring[0]));
        memmove(&s_ring_dig[0], &s_ring_dig[1],
                (BB_RING - 1) * sizeof(s_ring_dig[0]));
        s_st.ring[BB_RING - 1] = msg_id;
        s_ring_dig[BB_RING - 1] = digest;
    }
}

/* The digest of the payload that was written for this id, or 0 when the id is
 * unknown or came off the persisted ring (records written before this boot
 * carry no digest: the state slot has no room for one, and the id source is
 * strictly increasing, so "unknown" is treated as a resend -- bb_msg_rule). */
uint32_t bb_store_msg_digest(uint32_t msg_id)
{
    for (uint32_t i = 0; i < s_st.ring_n; i++) {
        if (s_st.ring[i] == msg_id) {
            return s_ring_dig[i];
        }
    }
    return 0;
}

long bb_store_append(uint8_t src, uint8_t kind, uint64_t t_host_ms,
                     const uint8_t *payload, uint32_t len, uint64_t now_ms,
                     uint32_t msg_id)
{
    static uint8_t rec[BB_HDR_LEN + BB_MAX_PAYLOAD];
    bb_meta_t m;
    uint8_t h[32];

    memset(&m, 0, sizeof(m));
    m.seq = s_st.seq;
    m.t_board_ms = now_ms;
    m.boot_count = s_st.boot;
    m.t_host_ms = t_host_ms;
    m.src = src;
    m.kind = kind;

    if (bb_build_record(&m, payload, len, s_st.head, rec, h) != 0) {
        return -1;
    }

    size_t want = (size_t)BB_HDR_LEN + len;
    FILE *f = fopen(BB_FILE, "ab");

    if (f == NULL) {
        ESP_LOGE(TAG, "open %s: errno %d", BB_FILE, errno);
        return -2;
    }
    size_t n = fwrite(rec, 1, want, f);
    int rc = fclose(f);
    if (n != want || rc != 0) {
        ESP_LOGE(TAG, "append %u B failed (%u written, rc %d)", (unsigned)want,
                 (unsigned)n, rc);
        return -3;
    }

    uint64_t seq = m.seq;
    uint64_t prev_bytes = s_st.file_bytes;
    uint8_t  prev_head[BB_CHAIN_LEN];
    uint32_t prev_ring_n = s_st.ring_n;
    uint32_t prev_ring[BB_RING];
    uint32_t prev_dig[BB_RING];

    memcpy(prev_ring, s_st.ring, sizeof(prev_ring));
    memcpy(prev_dig, s_ring_dig, sizeof(prev_dig));

    memcpy(prev_head, s_st.head, BB_CHAIN_LEN);
    s_st.seq++;
    memcpy(s_st.head, h, BB_CHAIN_LEN);
    s_st.file_bytes += want;
    if (msg_id != 0u && bb_store_msg_new(msg_id)) {
        /* Same state write as the record: see bb_store.h. */
        ring_push(msg_id, bb_payload32(payload, len));
    }
    if (s_idx != NULL) {
        /* keep the offset cache in step: the record just written starts at the
         * old committed length.  If the index does not cover every record now,
         * it is dropped and rebuilt on the next dump rather than trusted. */
        if (s_idx_n == (uint32_t)seq) {
            if (idx_reserve(s_idx_n + 1) == 0) {
                s_idx[s_idx_n++] = (uint32_t)prev_bytes;
            } else {
                idx_drop();
            }
        } else if (s_idx_n < (uint32_t)seq) {
            idx_drop();
        }
    }
    if (state_write() != 0) {
        /* The record is on the card but the Mac is about to be told "no".
         * Roll the card back to the last committed length and forget the
         * append: without this, a failed state write leaves a record whose
         * msg_id nobody remembers, and the retry writes a second copy. */
        ESP_LOGE(TAG, "state write failed after seq %llu: rolling back",
                 (unsigned long long)seq);
        truncate(BB_FILE, (off_t)prev_bytes);
        s_st.seq--;
        memcpy(s_st.head, prev_head, BB_CHAIN_LEN);
        s_st.file_bytes = prev_bytes;
        s_st.ring_n = prev_ring_n;
        memcpy(s_st.ring, prev_ring, sizeof(prev_ring));
        memcpy(s_ring_dig, prev_dig, sizeof(prev_dig));
        if (s_idx_n > (uint32_t)s_st.seq) {
            s_idx_n = (uint32_t)s_st.seq;
        }
        return -4;
    }
    return (long)seq;
}

int bb_store_msg_new(uint32_t msg_id)
{
    for (uint32_t i = 0; i < s_st.ring_n; i++) {
        if (s_st.ring[i] == msg_id) {
            return 0;
        }
    }
    return 1;
}


uint64_t bb_store_seq(void)
{
    return s_st.seq;
}

int bb_store_dump(uint32_t from_seq, uint32_t n, bb_emit_fn emit, void *ctx)
{
    static uint8_t rec[BB_HDR_LEN + BB_MAX_PAYLOAD];
    FILE *f = fopen(BB_FILE, "rb");
    uint32_t sent = 0;
    long start = 0;

    if (f == NULL) {
        return -1;
    }
    /* A one-record repair request should not cost a walk over the whole card:
     * jump to the nearest offset the index proved.  The build is one pass per
     * boot (s_idx_tried), so a failed build cannot turn every request into one
     * more full walk. */
    if (s_idx_n == 0 && !s_idx_tried) {
        idx_build();
    }
    if (s_idx_n > 0) {
        start = (long)s_idx[(from_seq < s_idx_n) ? from_seq : s_idx_n - 1];
    }
    if (fseek(f, start, SEEK_SET) != 0) {
        fclose(f);
        return -1;
    }
    for (;;) {
        if (fread(rec, 1, BB_HDR_LEN, f) != BB_HDR_LEN) {
            break;
        }
        if (bb_get_u32(rec + BB_O_MAGIC) != BB_MAGIC) {
            break;
        }
        uint32_t plen = bb_get_u32(rec + BB_O_PLEN);

        if (plen > BB_MAX_PAYLOAD) {
            break;
        }
        if (fread(rec + BB_HDR_LEN, 1, plen, f) != plen) {
            break;
        }
        uint64_t seq = bb_get_u64(rec + BB_O_SEQ);

        if (seq < from_seq) {
            continue;
        }
        if (sent >= n) {
            break;
        }
        uint32_t total = BB_HDR_LEN + plen;
        uint8_t  nfrag = (uint8_t)((total + BB_CHUNK - 1) / BB_CHUNK);

        for (uint32_t off = 0; off < total; off += BB_CHUNK) {
            uint32_t clen = (total - off > BB_CHUNK) ? BB_CHUNK : total - off;
            char line[BB_MAX_LINE + 8];
            int w = bb_build_dump_frame(line, sizeof(line), (uint32_t)seq,
                                        (uint8_t)(off / BB_CHUNK), nfrag,
                                        rec + off, clen);

            if (w > 0) {
                emit(line, w, ctx);
            }
        }
        sent++;
    }
    fclose(f);
    return (int)sent;
}

int bb_store_status(char *out, int cap)
{
    return snprintf(out, (size_t)cap,
                    "bb: seq=%llu boot=%u bytes=%llu file=%s",
                    (unsigned long long)s_st.seq, (unsigned)s_st.boot,
                    (unsigned long long)s_st.file_bytes, BB_FILE);
}

