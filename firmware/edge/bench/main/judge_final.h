/*
 * judge_final -- S2-07: the final judgement frame, platform-free.
 *
 * S2-05 ended with the coordinator pairing the two judges' ASR lines and
 * printing one answer to the Mac.  Nothing about that answer reached the card,
 * so "the label says PASS" and "the chain has a record" were two claims with no
 * link.  S2-07 adds the hop and this file is the whole of its format:
 *
 *     coordinator --ASF--> B --record(BB_SRC_JUDGEFINAL) + ASFR--> coordinator
 *     coordinator --ASFR--> Mac   (bb_seq for the label, or '-' = unlogged)
 *
 *     ASF|<req>|<task>|<case>|<va>|<vb>|<final>|<got_sha256 hex 64>\n
 *     ASFR|<req>|<seq>\n            B wrote record <seq>
 *     ASFR|<req>|<->\n              B did not write one
 *     payload = <req>|<task>|<case>|<va>|<vb>|<final>|<got_sha256 hex 64>
 *
 * `-` means that judge did not answer.  It is not a verdict and never becomes
 * one: one absent judge makes the final ERROR (S2-05's rule), two absent judges
 * is a frame nobody may build or accept.
 *
 * Compiled into unit B (writes the record), into the coordinator (builds the
 * frame, forwards the receipt, drops console spoofs) and into
 * tools/test_judge_final.c on the Mac, where tools/gen_judge_final_vectors.py
 * replays code/judge_final_model.py through it byte for byte.  One
 * implementation, three readers -- the same arrangement as judge_lib.c.
 */
#pragma once

#include <stdint.h>

#define JF_LINE_MAX  240        /* transport line limit, LF included */
#define JF_ABSENT    "-"
#define JF_DEDUP_SLOTS 64       /* "one record per req" history depth */

typedef struct {
    uint32_t req;
    uint32_t task;
    uint32_t case_id;
    char     va[16];            /* verdict or "-" */
    char     vb[16];
    char     final_v[16];       /* PASS/FAIL/UNKNOWN/ERROR/JUDGE_MISMATCH */
    uint8_t  got[32];
} jf_rec_t;

/* Frame builders.  -> bytes written (LF included) or -1.  Never "repairs"
 * a field it was not given: an inconsistent triple is refused. */
int jf_build_final(char *out, int cap, uint32_t req, uint32_t task,
                   uint32_t case_id, const char *va, const char *vb,
                   const char *final_v, const uint8_t got[32]);
int jf_build_receipt(char *out, int cap, uint32_t req, long seq);

/* Strict parsers: -> 0 ok, -1 anything else (no partial fill is promised). */
int jf_parse_final(const char *line, int len, jf_rec_t *out);
int jf_parse_receipt(const char *line, int len, uint32_t *req, long *seq);
/* seq is -1 when the receipt says "-" (no record). */

/* The record payload for one parsed frame: the frame minus tag and LF.
 * -> length or -1. */
int jf_payload(char *out, int cap, const jf_rec_t *r);

/* The consistency rule, exposed so both the builder and the parser use it. */
int jf_verdict_ok(const char *v);       /* PASS/FAIL/UNKNOWN/ERROR or "-" */
int jf_final_ok(const char *v);         /* the four above + JUDGE_MISMATCH */
int jf_check_final(const char *va, const char *vb, const char *final_v);

/* 1 if this console line claims to be a final judgement frame.  The console is
 * the Mac's serial port; only the coordinator's own pairing logic may emit
 * ASF/ASFR, so such a line is a spoof (coordinator prints E_SPOOF and drops
 * it, exactly as it already does for a console ASS|). */
int jf_console_spoof(const char *line, int len);

/* The last-N req table behind "a resent ASF writes no second record". */
typedef struct {
    uint32_t req[JF_DEDUP_SLOTS];
    long     seq[JF_DEDUP_SLOTS];
    uint8_t  used[JF_DEDUP_SLOTS];
    uint32_t tick;
} jf_dedup_t;

void jf_dedup_init(jf_dedup_t *d);
long jf_dedup_lookup(const jf_dedup_t *d, uint32_t req);  /* seq or -1 */
void jf_dedup_put(jf_dedup_t *d, uint32_t req, long seq);
