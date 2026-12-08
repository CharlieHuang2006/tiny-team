/*
 * judge_lib -- the answer-card judge, platform-free.
 *
 * This is the part of S2-05 that can be settled without a board: the card
 * library format (32-byte header + 48-byte sorted entries, hashes only), the
 * two normalisations, the binary search, and the fragment state machine that
 * turns one ASQ header plus AS1 fragments into exactly one reply line.
 *
 * code/judge_model.py in Project Stage 2 is the reference; tools/
 * gen_judge_vectors.py freezes its 25 vectors into judge_vectors.h and
 * tools/test_judge_lib.c replays them through this file.  If the two ever
 * disagree, the test is red -- that is the whole point of keeping this half
 * free of esp-idf.
 *
 * Wire (same bytes as 框架.md §3, judge_model.py):
 *
 *     ASQ|<req>|<task>|<case>|<len>|<sha256hex>    request header
 *     AS1|<req>|<i>|<n>|<b64(<=128B)>              submission fragment
 *     ASR|<req>|<task>|<case>|<verdict>|<hex>|<judge>
 *
 * The reply has no expected hash and no expected output -- there is nothing
 * in the library but a hash, so there is nothing to leak.
 */
#pragma once

#include <stdint.h>

#define JUDGE_LIB_MAGIC   0x31534E41u   /* 'ANS1' little-endian */
#define JUDGE_MAN_MAGIC   0x314D4E41u   /* 'ANM1' */
#define JUDGE_LIB_VER     1
#define JUDGE_HDR_LEN     32
#define JUDGE_ENTRY_LEN   48
#define JUDGE_MAN_LEN     64

#define JUDGE_NORM_EXACT  0
#define JUDGE_NORM_RSTRIP 1

#define JUDGE_LINE_MAX    240           /* transport line limit, LF included */
#define JUDGE_CHUNK       128           /* payload bytes per AS1 frame      */
/* A submission larger than this is refused with ERROR rather than assembled.
 * 1 KB is eight fragments; the bank's longest reference output is under 1 KB
 * (S2-04: biggest case 771 B), so this is a ceiling with headroom, not a
 * guess.  It also bounds the RAM one session can take. */
#define JUDGE_MAX_OUTPUT  1024
#define JUDGE_MAX_FRAGS   (JUDGE_MAX_OUTPUT / JUDGE_CHUNK)

/* The library copy in PSRAM.  One megabyte is the S2-04 upload ceiling. */
#define JUDGE_LIB_MAX     (1024u * 1024u)

/* A checked view of a library image (no copy; caller owns the bytes). */
typedef struct {
    const uint8_t *buf;
    uint32_t       len;
    uint32_t       count;
} jl_lib_t;

/* 0 if the image is a well-formed ans.bin, negative otherwise. */
int jl_lib_check(const uint8_t *buf, uint32_t len);
int jl_lib_open(const uint8_t *buf, uint32_t len, jl_lib_t *out);

/* Binary search by (task, case).  -> 1 found (norm/sha filled), 0 not there.
 * Negative only for a malformed library. */
int jl_lookup(const jl_lib_t *lib, uint32_t task, uint32_t case_id,
              uint8_t *norm, uint8_t sha[32]);

/* Normalise into out.  Returns 0, negative if cap is too small. */
int jl_normalize(uint8_t kind, const uint8_t *in, uint32_t len,
                 uint8_t *out, uint32_t cap, uint32_t *out_len);

/* One judge's verdict on one submission.  Writes the hash the reply carries
 * (32 bytes) and returns "PASS" / "FAIL" / "UNKNOWN". */
const char *jl_verdict(const jl_lib_t *lib, uint32_t task, uint32_t case_id,
                       const uint8_t *sub, uint32_t len, uint8_t got[32]);

/* Base64, strict: wrong length, wrong padding or a stray character is -1. */
int jl_b64_decode(const char *s, int n, uint8_t *out, int cap);
int jl_b64_encode(const uint8_t *in, int n, char *out, int cap);

/* The ANS1 manifest (64 B) and its bank digest.  crc32 is zlib-compatible. */
void jl_manifest(const uint8_t *lib, uint32_t len, uint8_t out[JUDGE_MAN_LEN]);
int  jl_manifest_check(const uint8_t *man, uint32_t len);

/* ---- one request in flight ---------------------------------------------- */
typedef struct {
    int             active;
    const jl_lib_t *lib;        /* the judge's index, set at init           */
    char            judge;      /* 'A' or 'B'; the reply says which one       */
    uint32_t req;
    uint32_t task;
    uint32_t case_id;
    uint32_t length;
    char     sha_hex[65];       /* as the header stated it (lowercase hex)  */
    int      nfrag;
    int      have;
    uint16_t have_mask;         /* bit i set: fragment i arrived            */
    uint8_t  frag_len[JUDGE_MAX_FRAGS];
    uint32_t buf_len;
    uint8_t  buf[JUDGE_MAX_OUTPUT];
} jl_session_t;

void jl_session_init(jl_session_t *s, const jl_lib_t *lib);

/* Which judge this session speaks for.  The host vector test keeps the default
 * ('B', the single judge the S2-04 model used); each board sets its own, so a
 * reply from A never claims to be B -- otherwise the coordinator would see two
 * B's and pair nothing. */
void jl_session_set_judge(jl_session_t *s, char judge);

/* Feed one line (with or without its trailing LF).
 *   >0  a reply was produced; out holds it, LF included, NUL-terminated
 *    0  nothing to answer yet
 *   <0  the frame is not acceptable and nothing is answered (the board logs
 *       it and drops it; a broken request never gets a verdict)
 */
int jl_session_feed(jl_session_t *s, const char *line, int len,
                    char *out, int cap);

/* Build an ERROR reply for a session that cannot be judged (library not
 * ready, card gone).  Used by judge.c before any frame is looked at. */
int jl_error_reply(char *out, int cap, uint32_t req, uint32_t task,
                   uint32_t case_id, char judge);

/* Reply builders, exposed so both the session and the glue use one format. */
int jl_reply(char *out, int cap, uint32_t req, uint32_t task, uint32_t case_id,
             const char *verdict, const uint8_t got[32], char judge);

/* The coordinator's rule, one implementation shared by the firmware and the
 * host vector test (it is the C twin of judge_model.assemble_reply):
 *   both judges, same verdict and same hash -> ASR (judge A's id)
 *   both judges, anything else               -> ASM, never a PASS
 *   one judge missing                        -> ASR ERROR, that judge's id
 * A missing judge is not "trust the one that answered": it is ERROR. */
int jl_pair(char *out, int cap, uint32_t req, uint32_t task, uint32_t case_id,
            const char *v_a, const uint8_t sha_a[32], int have_a,
            const char *v_b, const uint8_t sha_b[32], int have_b);

/* S2-07: the same rule, reduced to the one word the black-box record stores.
 *
 * jl_pair() and the final-judgement frame must never disagree about what the
 * answer was -- that would be two implementations of one ruling, which is how
 * a card record ends up saying PASS for an ASM line.  So jl_pair() is written
 * in terms of this function, and the coordinator calls it to fill ASF.
 *
 *   one or both judges missing        -> ERROR
 *   both, same verdict and same hash  -> that verdict
 *   both, anything else               -> JUDGE_MISMATCH */
#define JL_FINAL_LEN 16
void jl_final_verdict(const char *v_a, const uint8_t sha_a[32], int have_a,
                      const char *v_b, const uint8_t sha_b[32], int have_b,
                      char out[JL_FINAL_LEN]);

/* Parse one ASR line into its parts (used by the coordinator's pairing table
 * and by jl_pair above).  -> 0 ok, <0 not an ASR. */
int jl_parse_asr(const char *line, int len, uint32_t *req, uint32_t *task,
                 uint32_t *case_id, char verdict[8], uint8_t sha[32],
                 char *judge);

/* ---- library upload (ASU) and index sync (ASS) --------------------------
 *
 * The bytes travel the same way in both cases -- a header naming bank, length
 * and sha256, then AS2 fragments of at most 128 bytes -- so one state machine
 * serves both.  The only difference is which header each board may accept:
 * B takes ASU from the Mac; A takes ASS, which only B originates.  That is
 * what makes ruling ⑤ (A's index can only come from B) a property of the code
 * rather than a promise in a document. */
#define JL_UP_MORE   0
#define JL_UP_DONE   1
#define JL_UP_ERR  (-1)
#define JL_UP_SHA  (-2)
#define JL_UP_FULL (-3)

#define JL_MAX_FRAGS  (JUDGE_LIB_MAX / JUDGE_CHUNK)     /* 8192 */
#define JL_SEEN_BYTES ((JL_MAX_FRAGS + 7) / 8)          /* 1024 */

typedef struct {
    int       active;
    uint32_t  bank;
    uint32_t  length;
    char      sha_hex[65];
    uint32_t  nfrag;
    uint32_t  have;
    uint32_t  bytes;        /* sum of the chunks that actually arrived     */
    uint8_t  *buf;          /* caller owns; JL up to cap bytes             */
    uint32_t  cap;
    uint8_t   seen[JL_SEEN_BYTES];
} jl_up_t;

void jl_up_init(jl_up_t *u, uint8_t *buf, uint32_t cap);
/* One wire line.  -> JL_UP_MORE / JL_UP_DONE / JL_UP_ERR / JL_UP_FULL.
 * allow_asu is 1 on B and 0 on A (A must never accept a Mac-originated ASU). */
int  jl_up_feed(jl_up_t *u, const char *line, int len, int allow_asu);
/* 0 only if the assembled length and sha256 match the header.  A caller that
 * gets anything else must not commit the image. */
int  jl_up_check(const jl_up_t *u);
/* Entry count of a library image, by its 32-byte header. */
uint32_t jl_up_count(const uint8_t *buf, uint32_t len);

/* "ASL|<unit>|<ready>|<count>|<sha256hex>\\n" -- both boards answer this. */
int jl_status(char *out, int cap, char unit, int ready, uint32_t count,
              const uint8_t sha[32]);

/* "ASV|<unit>|<count>|<len>|<sha256(those bytes)>\\n" -- B re-reads the card
 * and says what it found; the Mac compares that with what it uploaded. */
int jl_asv(char *out, int cap, char unit, uint32_t count,
           const uint8_t *buf, uint32_t n);
