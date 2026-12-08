/*
 * bb_store -- where the black-box records live: /usb/s2/bb/bb.bin and a
 * fixed-size sidecar that survives a power cut.
 *
 * Why a sidecar and not "scan the file at boot": records are variable length,
 * so finding the last one means reading the whole file over USB, which at the
 * speeds S2-01 measured (4 KB in ~1.5 s for the first write) would mean
 * minutes of boot time.  The sidecar is 96 bytes and says exactly where the
 * chain stood after the last completed record:
 *
 *   magic 'BBS1' | seq u64 | head[32] | boot u32 | file_bytes u64 | last_msg u32
 *
 * Power cut in the middle of a record leaves the file longer than
 * `file_bytes`.  On boot the file is truncated back to `file_bytes`, so the
 * torn record never becomes a permanent hole in the middle of the chain: the
 * next record is written where the last good one ended, and the boot record
 * that follows says a reboot happened.
 *
 * Dedup: msg_id from the Mac is strictly increasing (persisted there).  A
 * resend after the Mac restarts therefore has msg_id <= last_msg and is
 * acknowledged without being written twice.
 */
#pragma once

#include <stdint.h>
#include "bb_rec.h"

typedef void (*bb_emit_fn)(const char *line, int len, void *ctx);

/* Mount is waited for separately: the card may not be in yet at boot. */
int  bb_store_ready(void);
int  bb_store_init(uint64_t now_ms);

/* Append one record.  Returns the seq it got, or negative.  msg_id (0 for a
 * system record) is remembered in the same state write as the record: if the
 * two were separate writes, a reset between them would leave the id unrecorded
 * and the Mac's retry would land a second copy. */
long bb_store_append(uint8_t src, uint8_t kind, uint64_t t_host_ms,
                     const uint8_t *payload, uint32_t len, uint64_t now_ms,
                     uint32_t msg_id);

/* 1 if msg_id has not been written recently. */
int  bb_store_msg_new(uint32_t msg_id);

/* S2-11: the payload digest written for this id, or 0 when unknown. */
uint32_t bb_store_msg_digest(uint32_t msg_id);

uint64_t bb_store_seq(void);

/* Read back [from_seq, from_seq+n) and hand each fragment to emit(). */
int  bb_store_dump(uint32_t from_seq, uint32_t n, bb_emit_fn emit, void *ctx);

/* For the console line: one compact status line. */
int  bb_store_status(char *out, int cap);
