#ifndef S2_TASK_LIB_H
#define S2_TASK_LIB_H

/* s2_task_lib -- the MT* wire format and the frame assembler (S2-09).
 *
 * Platform-free on purpose: no esp-idf, no malloc, no file I/O, so the host
 * test compiles this very file (tests/test_s2_task_lib.c) and the board runs
 * the bytes those tests pinned.  Wire, from 框架.md §2:
 *
 *   MTU|<task>|<src_len>|<sha256(src) 64 hex>          source header
 *   MTS|<task>|<i>|<n>|<b64(<=128 B)>                  source shard
 *   MTC|<task>|<case>|<case_len>|<sha256(payload)>     case header
 *   MCS|<task>|<case>|<i>|<n>|<b64(<=128 B)>           case shard
 *
 * Every shard is 128 decoded bytes at offset i*128, so a shard's position is
 * its index -- the assembler never trusts an offset from the wire.
 *
 * The assembler answers with one event per accepted line:
 *   ST_SRC_DONE   the source is complete and its sha256 matches the header
 *   ST_CASE_DONE  a case payload is complete and its sha256 matches
 *   ST_ERR        the frame was refused; *why points at a static reason
 * Anything else (ST_NONE) means "more shards needed".
 *
 * A refused frame leaves the transfer exactly as it was: the source and the
 * case in flight are still usable, nothing half-written is promoted.  A header
 * that arrives while an older transfer is open replaces it -- that is what a
 * Mac retry looks like, and refusing to replace it would wedge the runner.
 */

#include <stddef.h>
#include <stdint.h>

#define ST_SRC_MAX      4096            /* largest task source (bank max < 1 KiB) */
#define ST_PAY_MAX      1024            /* repr((args, expect)) ceiling            */
#define ST_CHUNK        128             /* decoded bytes per shard                 */
#define ST_MAX_FRAGS    32              /* 32*128 = 4096 B, the source ceiling      */
#define ST_REASON_MAX   40

typedef enum {
    ST_NONE = 0,
    ST_SRC_DONE,
    ST_CASE_DONE,
    ST_ERR,
} st_event_t;

typedef struct {
    /* source transfer */
    int      tid;
    int      have_src_hdr;
    int      slen;
    char     ssha[65];
    int      src_nfrag;
    int      src_len;
    uint32_t src_mask[ST_MAX_FRAGS / 32];
    /* case transfer */
    int      have_case;
    int      cid;
    int      clen;
    char     csha[65];
    int      pay_nfrag;
    int      pay_len;
    uint32_t pay_mask[ST_MAX_FRAGS / 32];
    /* buffers owned by the caller */
    uint8_t *src;
    uint8_t *pay;
} st_asm_t;

void st_init(st_asm_t *a, uint8_t *src, int src_cap, uint8_t *pay, int pay_cap);

/* Feed one line (no LF needed, but tolerated).  *why is set only on ST_ERR. */
st_event_t st_feed(st_asm_t *a, const char *line, int len, const char **why);

/* Copy out the assembled source / payload; -1 if not complete. */
int st_src(const st_asm_t *a, const uint8_t **buf, int *len);
int st_payload(const st_asm_t *a, const uint8_t **buf, int *len);

/* Drop the case in flight (after it has been run). */
void st_case_reset(st_asm_t *a);

/* sha256, exposed for the tests and for the MTR got_sha field. */
void st_sha256(const uint8_t *data, size_t len, uint8_t out[32]);
void st_hex(const uint8_t *in, size_t len, char *out);   /* out: 2*len+1 */

#endif /* S2_TASK_LIB_H */
