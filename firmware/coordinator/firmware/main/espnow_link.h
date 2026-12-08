#pragma once

#include <stdint.h>
#include <stdbool.h>

/*
 * T-16: ESP-NOW constants.  Included by espnow_link.c only; the public API is
 * still mesh.h (same four function names and signatures), so main.c and
 * bench_main.c do not change.
 *
 * Why ESP-NOW: ESP-MESH never got the uplink window under 1 s in the no-router
 * fixed-root topology (T-03..T-15); see 03-工单/T-15.md §0.  ESP-NOW is a plain
 * unicast link with an 802.11 ACK, so "did it arrive" stops depending on the
 * mesh forwarding window.
 */

/* Byte counts measured before writing this file, so the frame limit is a fact
 * and not a guess:
 *   downlink (coordinator -> child) max 237 B  raw/T-13-probe-noreset.log:3
 *   uplink   (child -> coordinator) max 151 B  raw/T-06-liveness.log
 * ESP_NOW_MAX_DATA_LEN is 250 on this IDF (v5.3.6, esp_now.h:52) and
 * esp_now_send wants the length to be *less* than that.  240 leaves margin and
 * covers both directions, so this transport does not fragment.  Anything
 * longer is refused loudly (tx_toobig) rather than silently dropped. */
#define ENOW_MAX_PAYLOAD 240

#define ENOW_CHANNEL 1

/* Placeholder MACs (locally administered 02:00:00:00:00:0N): set your own boards here.
 * Peers.  A and B come from the coordinator's station-join logs (T-16 §3);
 * the root's STA MAC is read from this task's own boot log, not derived from
 * the softAP address (see 回报 §2 for the line that proves it). */
#define ENOW_PEER_A_INIT    { 0x02, 0x00, 0x00, 0x00, 0x00, 0x02 }
#define ENOW_PEER_B_INIT    { 0x02, 0x00, 0x00, 0x00, 0x00, 0x03 }
#define ENOW_PEER_ROOT_INIT { 0x02, 0x00, 0x00, 0x00, 0x00, 0x01 }

/* S2-34: the transport keys are no longer constants in this header.  Each build
 * reads 16 B PMK + one 16 B LMK + one 32 B identity key per link from
 * s234_keys.h, which 4.1/code/s234_keys.py generates with os.urandom and which
 * git never sees.  The 2026-11-30 S2-33 run showed why: a leaked LMK_A let the
 * test sender forge accepted frames (R4 50/50), so a key that ships in the
 * source tree has to be treated as public.
 *
 * Envelope (13 B) added in front of every payload by espnow_link.c:
 *   type(1) | ctr(4) | payload | tag(8)   ->  app payload max 227 B
 * and the boot-time "[AUTH] vec=..." lines must match
 * 4.1/code/vectors/s234_vectors.json. */
#define ENOW_APP_MAX_PAYLOAD (ENOW_MAX_PAYLOAD - 13)

/* S2-34 ruling (cc lane only): the longest `cc` line measured is 237 B, which
 * does not fit 227 B.  Only a payload starting with {"t":"cc" is split, into
 *   CC1|<id:4 hex>|<idx:2 hex>|<n:2 hex>|<chunk>   (15 B header, 212 B chunk)
 * and joined again on the receiving side; ENOW_MAX_PAYLOAD stays 240 and the
 * other lanes keep their old one-frame shape.  Reference implementation and
 * tests: 4.1/code/s234_ccfrag.py, 4.1/code/tests/test_s234_ccfrag.py. */

/* The Mac-side reference implementation and the vectors live in
 * 4.1/code/s234_frame.py and 4.1/code/vectors/s234_vectors.json. */

