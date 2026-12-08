/*
 * ledger -- the byte-exact record format of the bench's long-term memory.
 *
 * Two record types share one 128-byte slot and one hash chain:
 *
 *   CELL  what a finished cell measured (the matrix row)
 *   EVNT  what the watcher saw, and when (the observational log)
 *
 * A third, KNWL, carries what is *known* about the source; it shares the slot
 * size and the chain, but it is not produced by the board (see
 * mem_dump.py --add-knwl).
 *
 * Nothing here touches the file system, FreeRTOS or esp-idf: the same code is
 * compiled into the firmware (bench/main/usb_mem.c) and into the host test
 * (bench/tools/test_ledger.c).  The chain must never have two implementations.
 *
 * Layout is little-endian and byte-exact.  The file format is an interface: a
 * reader that forgets one offset reads a different history.
 */
#pragma once

#include <stddef.h>
#include <stdint.h>

#define LEDGER_REC_SIZE   128
#define LEDGER_CHAIN_LEN  32

/* This header owns every record type that shares the 128-byte slot, CELL
 * included: usb_mem.h depends on ledger.h, never the other way round. */
typedef struct {
    uint32_t magic;      /* 0   MEM_MAGIC_CELL, else this slot is dead      */
    uint8_t  unit;       /* 4   'A' n8, 'B' n16                             */
    uint8_t  nphase;     /* 5   phases in the matrix, so the row rebuilds   */
    uint16_t phase;      /* 6                                               */
    uint16_t run;        /* 8                                               */
    uint16_t boots;      /* 10  boots counter, orders across power cuts      */
    uint16_t T;          /* 12  period used for this cell                   */
    uint8_t  seed;       /* 14  1 = started from remembered water            */
    uint8_t  pad0;       /* 15                                              */
    float    g;          /* 16  coupling actually used                      */
    float    diam;       /* 20                                              */
    float    drift;      /* 24                                              */
    float    errf;       /* 28                                              */
    float    err;        /* 32                                              */
    float    cut[6];     /* 36  the partition the eye held                  */
    float    h_closed;   /* 60                                              */
    float    h_open;     /* 64                                              */
    uint32_t ctrl_steps; /* 68                                              */
    uint32_t crc;        /* 72  CRC32 over 0..71                            */
    uint8_t  code[4];    /* 76  donor: unit, run, phase, 0                  */
    uint8_t  pad1[48];   /* 80                                              */
} mem_cell_t;

#define MEM_CELL_SIZE   LEDGER_REC_SIZE
#define MEM_MAGIC_CELL  0x4C4C4543u   /* 'CELL', LE bytes C E L L */


#define LEDGER_MAGIC_EVNT 0x544E5645u   /* 'EVNT', LE bytes E V N T */
#define LEDGER_MAGIC_KNWL 0x4C574E4Bu   /* 'KNWL' */

/* kind -- the fine classification.  The `rule` field keeps its old meaning
 * (1..4 = R1..R4) and is 0 for system events; for rule events kind == rule-1. */
#define LK_R1          0
#define LK_R2          1
#define LK_R3          2
#define LK_R4          3
#define LK_CELL        4
#define LK_RUN_END     5
#define LK_MOUNT       6
#define LK_CHAIN_FAIL  7
#define LK_KSUPPRESS   8

/* flags */
#define LF_MERGED      0x0001   /* repeats folded into the previous record */
#define LF_SEGMENT     0x0008   /* first record of a new segment file      */

typedef struct {
    uint32_t magic;         /* 0   LEDGER_MAGIC_EVNT                        */
    uint8_t  unit;          /* 4   'A' / 'B'                                */
    uint8_t  rule;          /* 5   1..4 for rule events, 0 for system       */
    uint16_t flags;         /* 6   LF_*                                     */
    uint64_t seq;           /* 8   global record index; must equal its slot */
    uint64_t uptime_us;     /* 16  esp_timer_get_time() at emission         */
    uint32_t window_ms;     /* 24  window the metrics were measured over    */
    float    metric_a;      /* 28  LZ rate                                  */
    float    metric_b;      /* 32  novelty ratio                            */
    float    metric_c;      /* 36  h1, bits per symbol                      */
    float    thresh[6];     /* 40  what the rule compared against           */
    uint8_t  chain[32];     /* 64  chain head after this record             */
    uint32_t crc;           /* 96  CRC32 over 0..63: the header, *not* the
                             *     chain.  The chain is derived data and is
                             *     checked against the preceding records, so
                             *     putting it inside the CRC would make the
                             *     two checks circular.                     */
    uint8_t  kind;          /* 100 LK_*                                     */
    uint8_t  sev;           /* 101 1 = may affect a verdict, 0 = suppressed */
    uint8_t  deg;           /* 102 blind/syms * 255, one byte is plenty     */
    uint8_t  lz_dfn;        /* 103 0 while the dictionary is block-mode     */
    uint8_t  pad1[24];      /* 104 float h_closed-h_open goes at 104        */
} ledger_evnt_t;

typedef struct {
    uint32_t magic;         /* 0   LEDGER_MAGIC_KNWL                        */
    uint8_t  ver;           /* 4                                            */
    uint8_t  family;        /* 5   'D' = deg, 'R' = rate, ...               */
    uint8_t  conf;          /* 6   0..100                                   */
    uint8_t  kind;          /* 7   what it matches: 0..3 = R1..R4, 4 = deg  */
    uint8_t  pattern[16];   /* 8   pattern[0]=rule, pattern[1]=deg ceiling  */
    uint64_t expires_unix;  /* 24  mandatory; 0 = never (discouraged)       */
    char     source[32];    /* 32                                            */
    char     note[60];      /* 64                                            */
    uint32_t crc;           /* 124 CRC32 over 0..123                        */
} ledger_knwl_t;

/* Compile-time size guarantees where the language has them (C11 and later --
 * esp-idf builds with gnu17).  Under C99 the same three sizes are checked at
 * run time by test_ledger's L1, so nothing silently slips through. */
#if defined(__STDC_VERSION__) && __STDC_VERSION__ >= 201112L
_Static_assert(sizeof(mem_cell_t)    == LEDGER_REC_SIZE, "cell must be 128 B");
_Static_assert(sizeof(ledger_evnt_t) == LEDGER_REC_SIZE, "evnt must be 128 B");
_Static_assert(sizeof(ledger_knwl_t) == LEDGER_REC_SIZE, "knwl must be 128 B");
#endif

/* CRC32 in the firmware's own convention: esp_rom_crc32_le(0, buf, n) equals
 * zlib.crc32(buf) byte for byte (both invert at the two ends). */
uint32_t ledger_crc(const void *buf, size_t n);

/* CELL -------------------------------------------------------------------- */
int  ledger_cell_seal(mem_cell_t *c);     /* set magic + crc; 0 */
int  ledger_cell_ok(const mem_cell_t *c); /* 1 valid, 0 dead slot / torn write */

/* EVNT -------------------------------------------------------------------- */
int  ledger_evnt_seal(ledger_evnt_t *e);
int  ledger_evnt_ok(const ledger_evnt_t *e);

/* SHA-256 / chain ---------------------------------------------------------- */
void ledger_sha256(const void *buf, size_t n, uint8_t out[LEDGER_CHAIN_LEN]);

/* chain_k = SHA256(chain_{k-1} || le64(seq_k) || le32(crc32(record_k))) */
void ledger_chain_step(const uint8_t prev[LEDGER_CHAIN_LEN], uint64_t seq,
                       uint32_t rec_crc, uint8_t out[LEDGER_CHAIN_LEN]);

/* KNWL -------------------------------------------------------------------- */
#define LEDGER_KNWL_OK        0
#define LEDGER_KNWL_EXPIRED   1
#define LEDGER_KNWL_INVALID  (-1)

/* have_clock == 0 means the board has no wall time: the entry is applied and
 * the caller must say so on the console.  Silently assuming "not expired" is
 * how a knowledge base starts killing true alarms a year later. */
int ledger_knwl_ok(const ledger_knwl_t *k, int64_t now_unix, int have_clock);

/* Does this entry apply to this event?  Returns 1 or 0; expiry is NOT decided
 * here -- the caller asks ledger_knwl_ok() first, because "expired" and "does
 * not apply" must stay different answers (one drops the entry, the other just
 * leaves the event alone).
 *
 *   k->kind 0..3   names one rule (LK_R1..LK_R4) and must equal ev_kind
 *   k->kind 4      a blanket deg ceiling: applies to any rule event
 *   pattern[0]     rule id to match, or 0 for "any rule"
 *   pattern[1]     deg ceiling; the event matches while ev_deg <= it            */
int ledger_knwl_match(const ledger_knwl_t *k, uint8_t ev_kind,
                      uint8_t ev_rule, uint8_t ev_deg);

/* Where the board thinks it is.  Written by the sweep, read by the watcher. */
void ledger_set_context(uint16_t run, uint16_t phase);
void ledger_context(uint16_t *run, uint16_t *phase);
