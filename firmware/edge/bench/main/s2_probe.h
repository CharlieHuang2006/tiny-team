/*
 * s2_probe -- the four kilobytes S2-01 writes to the card and reads back.
 *
 * Platform-free on purpose: the same file is compiled into the firmware and
 * into the host test (bench/tools/test_s2_probe.c), so "what a clean round
 * trip looks like" is defined exactly once.  If the payload lived inside
 * usb_mem.c, the test would have to copy it, and a copy is a thing that can
 * drift.
 */
#pragma once

#include <stddef.h>
#include <stdint.h>

/* 4096 = one FAT allocation unit and eight 512-byte sectors: big enough that a
 * reader which quietly caps a transfer, or a writer that loses the tail of a
 * block, cannot pass by accident. */
#define S2_PROBE_LEN 4096

/* Fill n bytes with the fixed-seed payload.  Deterministic across boots and
 * boards; never depends on the buffer's prior contents. */
void s2_probe_fill(uint8_t *buf, size_t n);

/* 1 if a[0..n) == b[0..n), else 0 with *off set to the first differing index
 * (off may be NULL when the caller only wants the verdict). */
int s2_probe_same(const uint8_t *a, const uint8_t *b, size_t n, size_t *off);

/* Lowercase hex of SHA-256(buf, n), NUL-terminated, 65 bytes.  Uses the
 * ledger's own SHA-256 so the probe and the hash chain cannot disagree about
 * what a hash is. */
void s2_probe_sha256_hex(const void *buf, size_t n, char out[65]);
