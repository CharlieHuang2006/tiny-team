/*
 * usb_mem -- a USB stick as the bench's long-term memory.
 *
 * Separate lane from the matrix framework: nothing here changes a cell, the
 * NVS record, or the verdict estimator.  The stick is a second sink for the
 * same numbers, plus (optionally) a source for the eye's starting partition.
 *
 * One finished cell == one fixed 128-byte record, appended to
 * /usb/chaos/mem.bin (then mem.001, mem.002 ... every 8 MB).  Fixed size with a
 * magic and its own CRC means a torn write (cable yanked mid-append) costs at
 * most one record and never corrupts the ones already on the stick: the reader
 * revalidates every record on its own.  It also means the file is already
 * sharded into 128-byte slots, which is what B (a modular memory centre inside
 * the stick) will need.
 *
 * Since M2a the same slots also carry EVNT (what the watcher saw) and KNWL (what
 * was learned), and every record is bound to the one before it by a SHA-256
 * chain, so a record cannot be edited, moved or deleted without the head
 * changing.  This module is the chain's only writer.
 */
#pragma once

#include <stdint.h>
#include <stdbool.h>

/* Every record type in this lane -- CELL, EVNT, KNWL -- is defined in ledger.h,
 * because they share one 128-byte slot and one hash chain. */
#include "ledger.h"

/* Start the host task.  Non-blocking: the stick may not be plugged in yet,
 * and it may be unplugged and replugged at any time. */
int  usb_mem_init(void);

/* Block until a stick is mounted, or ms elapses.  Returns true if mounted. */
bool usb_mem_wait_ready(uint32_t ms);

/* Append one cell.  0 if it was queued for the stick, negative if there is no
 * stick (or no room in the queue -- a yanked cable must never stall the sweep).
 * Returns before the bytes reach the stick: the filesystem write happens in the
 * usbmem task, because the FAT layer has no bounded wait on a stick that goes
 * quiet mid-transfer, and this is called from the sweep's own task. */
int  usb_mem_save(const mem_cell_t *c);

/* Read every valid record back and return the one with the lowest errf, i.e.
 * the sharpest the eye ever got.  Returns the number of valid records on
 * success, negative on failure.  Zero errf means "no verdict recorded", so
 * those never win. */
int  usb_mem_recall(mem_cell_t *out);

/* Number of valid records seen at the last scan (-1 if never scanned). */
int  usb_mem_count(void);

/* True once a stick has been mounted and scanned. */
bool usb_mem_ready(void);

/* ---- the ledger lane (M2a) ---------------------------------------------- *
 * One writer, one chain.  Everything below is safe to call from any task, and
 * nothing below blocks on the filesystem: the bytes reach the stick in the
 * usbmem task, because the FAT layer has no bounded wait on a stick that goes
 * quiet mid-transfer. */

/* Hand one event to the writer.  0 queued, -1 no stick, -2 queue full (counted
 * in usb_mem_evdrop()).  `seq`, `chain` and `crc` may be left zero: they are
 * filled at write time, in the writer's order -- which is the only order that
 * equals the order on the stick. */
int usb_mem_event(const ledger_evnt_t *e);

/* Last valid CELL by (run, phase); a tie goes to the later record, because the
 * later one is the one that actually ran.  Returns the number of valid cells,
 * -1 if there is no stick, -3 if nothing is remembered. */
int usb_mem_tail(mem_cell_t *out);

/* The chain head over everything on the stick, in bytes as they are stored.
 * All zero before the first scan.  This value must match the host's
 * `mem_dump.py --verify-chain` to the last byte, or one of the two readers is
 * wrong about the format. */
int usb_mem_chain(uint8_t out[LEDGER_CHAIN_LEN]);

/* Copy at most `max` valid KNWL records.  Returns how many were read. */
int usb_mem_knwl_read(ledger_knwl_t *out, int max);

/* Events dropped because the queue was full.  Monotonic; a non-zero value at
 * the end of a campaign means the log is incomplete and says so. */
long usb_mem_evdrop(void);
