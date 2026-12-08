/*
 * mt_final -- S2-10: the A/B double-run result, and the record that proves it.
 *
 * S2-09 ran one board at a time: the Mac picked a target, and that board's
 * answer was the answer.  S2-10 sends the same task to both boards, so
 * "the result" is now a *pairing* decision, and the pairing has to be visible
 * both to the Mac (which writes the report) and to the card (which is the
 * evidence).  One format, three readers:
 *
 *     Mac --MT*--> coordinator --MT*--> A and B
 *     A,B --MTR/MTB--> coordinator: pair(task, case) -> MTX to the Mac
 *                                  and MTF to B -> record(BB_SRC_TASK=5)
 *     B --MTFR(task, case, run, seq)--> coordinator --> Mac (or '-' = unlogged)
 *
 *     MTF|<task>|<case>|<final>|<va>|<vb>|<got_sha|->|<run>\n    coordinator -> B
 *     MTX|<task>|<case>|<final>|<va>|<vb>|<got_sha|->|<run>\n    coordinator -> Mac
 *     MTFR|<task>|<case>|<run>|<seq|->\n                        B -> coordinator
 *
 * `-` in va/vb means that board did not answer: one absent board makes the
 * final ERROR, never the other board's verdict on its own (same rule S2-05
 * used for its two judges).  A difference in verdict **or** in got_repr is
 * RUN_MISMATCH and is never PASS, and it is never retried into a PASS.
 *
 * `<run>` is 16 lowercase hex: the first 16 hex of sha256(source).  The bank
 * runs one (task, case) once per solution (282 rows, 60 pairs), so the run id
 * is what keeps 282 rows from collapsing into 60 -- and it is still stable
 * across a retry, which is what makes de-duplication honest.
 *
 * Payload on the card = the MTF line minus `MTF|` and minus LF (框架.md §6,
 * S2-10 revision).  MTX exists so the Mac never has to parse a frame meant for
 * the board, and MTF/MTX can therefore never be mistaken for one another.
 *
 * No esp-idf here: compiled into unit B, into the coordinator, and into
 * tools/test_mt_final.c on the Mac, exactly like judge_final.c.
 */
#pragma once

#include <stdint.h>

#define MT_LINE_MAX     240     /* transport line limit, LF included */
#define MT_ABSENT       "-"
#define MT_DEDUP_SLOTS  64      /* "a resent solution writes no record" depth */
#define MT_RUN_HEX      16

typedef struct {
    uint32_t task;
    uint32_t case_id;
    char     final_v[16];       /* PASS/FAIL/.../RUN_MISMATCH */
    char     va[16];            /* verdict or "-" */
    char     vb[16];
    char     got_hex[65];       /* 64 lowercase hex, or "-" */
    char     run[MT_RUN_HEX + 1];
} mt_rec_t;

/* Frame builders.  -> bytes written (LF included) or -1.  An inconsistent
 * triple (see mt_check_final) is refused, never repaired. */
int mt_build_final(char *out, int cap, uint32_t task, uint32_t case_id,
                   const char *final_v, const char *va, const char *vb,
                   const char *got_hex, const char *run);
int mt_build_result(char *out, int cap, uint32_t task, uint32_t case_id,
                    const char *final_v, const char *va, const char *vb,
                    const char *got_hex, const char *run);
int mt_build_receipt(char *out, int cap, uint32_t task, uint32_t case_id,
                     const char *run, long seq);

/* Strict parsers: -> 0 ok, -1 anything else (no partial fill is promised). */
int mt_parse_final(const char *line, int len, mt_rec_t *out);     /* MTF| */
int mt_parse_receipt(const char *line, int len, uint32_t *task,
                     uint32_t *case_id, char run[MT_RUN_HEX + 1], long *seq);

/* Record payload: the frame minus tag and LF.  -> length or -1. */
int mt_payload(char *out, int cap, const mt_rec_t *r);

/* The rule, shared by builder and parser. */
int mt_verdict_ok(const char *v);       /* the six verdicts or "-" */
/* S2-11: a run id on the wire is 16 lowercase hex, exactly as the receipt
 * carries it; MTU may name the dispatch instead of leaving it to sha[:16]. */
int mt_run_ok(const char *s);
int mt_final_ok(const char *v);         /* the six + RUN_MISMATCH */
int mt_check_final(const char *va, const char *vb, const char *final_v);

/* 1 if this console line claims a frame only the coordinator/B may emit.
 * The console is the Mac's port: a serial MTF/MTFR/MTR/MTB/MTX would let the
 * Mac invent a result or a receipt, so it is E_SPOOF and dropped. */
int mt_console_spoof(const char *line, int len);

/* The last-N table behind "the same result sent twice writes one record".
 *
 * S2-10: the key is (task, case, run, payload hash), not (task, case, run).
 * The first version keyed on the request, and the RUN_MISMATCH injection then
 * exposed the difference: the same solution injected with a different final is
 * a *different fact*, and the chain must be able to hold both -- otherwise the
 * card silently keeps the old verdict while the Mac saw a mismatch (2 of 10
 * injections hit the ring and produced no record).  A retry of the same result
 * still writes nothing, which is the property the ticket asks for. */
typedef struct {
    uint32_t task[MT_DEDUP_SLOTS];
    uint32_t case_id[MT_DEDUP_SLOTS];
    char     run[MT_DEDUP_SLOTS][MT_RUN_HEX + 1];
    uint32_t pay32[MT_DEDUP_SLOTS];     /* FNV-1a of the payload */
    long     seq[MT_DEDUP_SLOTS];
    uint8_t  used[MT_DEDUP_SLOTS];
    uint32_t tick;
} mt_dedup_t;

void mt_dedup_init(mt_dedup_t *d);
uint32_t mt_pay32(const char *s, int len);      /* the key's payload half */
long mt_dedup_lookup(const mt_dedup_t *d, uint32_t task, uint32_t case_id,
                     const char *run, uint32_t pay32);       /* seq or -1 */
void mt_dedup_put(mt_dedup_t *d, uint32_t task, uint32_t case_id,
                  const char *run, uint32_t pay32, long seq);
