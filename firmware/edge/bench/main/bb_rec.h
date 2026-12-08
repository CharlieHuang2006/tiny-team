/*
 * bb_rec -- the black-box record and the wire frame, platform-free.
 *
 * The same file is compiled into the firmware (unit B) and into the host test
 * (tools/test_bb_rec.c), exactly like ledger.c: one implementation, two
 * readers.  `code/bb_model.py` in Project Stage 2 is the independent Python
 * model, and tools/gen_bb_vectors.py freezes a set of its outputs into
 * bb_vectors.h; the host test replays those vectors here and must reproduce
 * the same SHA-256, byte for byte.
 *
 * Layout (little-endian) is the same 140-byte header the model uses:
 *
 *   0 magic 'BBR1'  4 ver  5 flags  6 source  7 kind
 *   8 seq(u64)  16 t_board_ms(u64)  24 boot_count(u32)  28 t_host_ms(u64)
 *   36 payload_len(u32)  40 sha256(payload)  72 prev_hash
 *   104 crc32 over [0,104)+payload  108 rec_hash
 *   140 payload
 *
 * rec_hash = SHA256(prev_hash || le64(seq) || SHA256(header[0..104)||payload))
 *
 * The chain binds the *content digest*, not the CRC: CRC32 is linear, so a
 * forged header field can put it back exactly (S2-02 defect).  The CRC stays
 * as the cheap "was this record cut short" test.
 */
#pragma once

#include <stddef.h>
#include <stdint.h>

#define BB_MAGIC        0x31524242u   /* 'BBR1' little-endian */
#define BB_VER          1
#define BB_HDR_LEN      140
#define BB_CHAIN_LEN    32

#define BB_O_MAGIC      0
#define BB_O_VER        4
#define BB_O_FLAGS      5
#define BB_O_SRC        6
#define BB_O_KIND       7
#define BB_O_SEQ        8
#define BB_O_TBOARD     16
#define BB_O_BOOT       24
#define BB_O_THOST      28
#define BB_O_PLEN       36
#define BB_O_SHA        40
#define BB_O_PREV       72
#define BB_O_CRC        104
#define BB_O_HASH       108
#define BB_O_PAYLOAD    140

#define BB_SRC_HEARTBEAT 0
#define BB_SRC_MINITASK  1
#define BB_SRC_MINIREPLY 2
#define BB_SRC_SYS       3
/* S2-07: one record per final judgement (the paired A+B answer, including
 * JUDGE_MISMATCH).  Unit B writes these; the record's payload is the ASF frame
 * without its tag and LF (framework §10), so the card and the Mac's label
 * compare field by field.  A new src value rather than a new `kind`, because
 * "who wrote this" is what the source byte means. */
#define BB_SRC_JUDGEFINAL 4
/* S2-10: one record per paired A/B run, written by B when the coordinator sends
 * an MTF frame (framework §6, S2-10 revision).  The payload is the MTF line
 * minus its tag and LF -- `<task>|<case>|<final>|<va>|<vb>|<got_sha>|<run>` --
 * so the card and the Mac's jsonl compare field by field, and `<run>` (the
 * solution's source sha prefix) is what lets 282 rows coexist on one chain. */
#define BB_SRC_TASK      5

#define BB_KIND_LINE      0
#define BB_KIND_FRAG_LOST 1
#define BB_KIND_BOOT      2

/* S2-11: what to do with a completed message whose msg_id was written before.
 * The card is the black box; "receipt = written" must hold for every receipt,
 * so a *different* message reusing an id cannot be answered as if it were the
 * old one (S2-10 cases.md 失败 29: 15 receipts, 6 records).  The decision is a
 * pure function so the host test can pin it:
 *
 *   not seen                    -> WRITE     (the normal case)
 *   seen, same payload digest   -> DUP       (a resend: ack the old seq)
 *   seen, other payload digest  -> CONFLICT  (do not write, answer E_DUP_CONFLICT)
 *   seen, digest unknown        -> DUP       (written before a reboot: the old,
 *                                             strictly increasing-id rule)
 */
#define BB_MSG_WRITE     1
#define BB_MSG_DUP       0
#define BB_MSG_CONFLICT (-1)

int bb_msg_rule(int seen, uint32_t prev_digest, uint32_t new_digest);

/* FNV-1a over a payload: the digest the rule above compares. */
uint32_t bb_payload32(const uint8_t *p, uint32_t n);

#define BB_MAX_LINE     240      /* transport line limit, newline included */
#define BB_CHUNK        128      /* payload bytes per frame               */
#define BB_FRAG_TIMEOUT 2000     /* ms: an unfinished message older than this is lost */

/* A message is a heartbeat line, so 2 KB is generous; anything larger is
 * refused as lost rather than eating the board's internal RAM. */
#define BB_MAX_PAYLOAD  2048
#define BB_ASM_SLOTS    2

typedef struct {
    uint64_t seq;
    uint64_t t_board_ms;
    uint64_t t_host_ms;
    uint32_t boot_count;
    uint32_t msg_id;      /* wire message this record completed (0 for sys) */
    uint8_t  src;
    uint8_t  kind;
} bb_meta_t;

typedef struct {
    uint32_t msg_id;
    uint64_t t_host_ms;
    uint8_t  src;
    uint8_t  kind;
    uint8_t  frag_i;
    uint8_t  frag_n;
    uint32_t chunk_len;
} bb_frame_t;

typedef void (*bb_sink_fn)(void *ctx, const bb_meta_t *meta,
                           const uint8_t *payload, uint32_t len);

/* Little-endian field access, for the reader (bb_store.c) and the tests. */
uint32_t bb_get_u32(const uint8_t *p);
uint64_t bb_get_u64(const uint8_t *p);

/* Build one record.  out must have room for BB_HDR_LEN + plen.  out_hash (may
 * be NULL) receives rec_hash, i.e. the next record's prev_hash. */
int bb_build_record(const bb_meta_t *m, const uint8_t *payload, uint32_t plen,
                    const uint8_t prev[BB_CHAIN_LEN], uint8_t *out,
                    uint8_t out_hash[BB_CHAIN_LEN]);

/* Parse one wire line ("BB1|..."), writing the decoded chunk into chunkbuf.
 * Returns 0 on success, negative on any deviation -- the board never guesses. */
int bb_parse_frame(const char *line, int len, bb_frame_t *f,
                   uint8_t *chunkbuf, size_t cap);

/* Frame -> text, for bb_dump.  Returns the line length (with '\n') or negative. */
int bb_build_dump_frame(char *out, size_t cap, uint32_t seq, uint8_t frag_i,
                        uint8_t frag_n, const uint8_t *chunk, uint32_t len);

/* Base64 helpers (standard alphabet, '=' padding). */
int bb_b64_decode(const char *src, int n, uint8_t *out, size_t cap);
int bb_b64_encode(const uint8_t *src, uint32_t n, char *out, size_t cap);

typedef struct {
    uint8_t  used;
    uint32_t msg_id;
    uint64_t t_host_ms;
    uint64_t first_ms;
    uint8_t  src;
    uint8_t  kind;
    uint8_t  frag_n;
    uint8_t  have;
    uint8_t  got[255];
    uint32_t len[255];
    uint32_t total;
    uint8_t  buf[BB_MAX_PAYLOAD];
} bb_msg_t;

typedef struct {
    bb_msg_t slot[BB_ASM_SLOTS];
} bb_asm_t;

void bb_asm_init(bb_asm_t *a);

/* Feed one frame.  Completed messages and lost ones are both delivered through
 * `sink`, in the order they resolve.  Returns 0, or negative if the frame was
 * rejected (the caller may log it; nothing is written). */
int bb_asm_feed(bb_asm_t *a, uint64_t now_ms, const bb_frame_t *f,
                const uint8_t *chunk, bb_sink_fn sink, void *ctx);

/* Deliver anything that has been waiting longer than BB_FRAG_TIMEOUT.
 * Returns the number of messages declared lost. */
int bb_asm_tick(bb_asm_t *a, uint64_t now_ms, bb_sink_fn sink, void *ctx);

/* Deliver everything still half-assembled (shutdown, or a dump request). */
int bb_asm_flush(bb_asm_t *a, uint64_t now_ms, bb_sink_fn sink, void *ctx);
