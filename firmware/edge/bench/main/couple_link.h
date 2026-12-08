/*
 * couple_link -- the wire between the two units.
 *
 * THE NUMBER THAT DECIDES WHETHER THIS WORKS AT ALL
 *
 *   engine step        0.01 t.u. at ~1.4 us      -> 1 step  = 1.4 us
 *   frame              16 bytes = 160 bits
 *   at 2 Mbaud                                   80 us     = ~57 steps
 *   exchange period    one frame per COUPLE_EVERY symbols
 *
 * So the peer's state is always tens of engine steps old.  This is not a bug
 * to be optimised away: a UART cannot deliver a state faster than the wire
 * carries it, and the two boards share no clock.  What the design owes the
 * experiment is not zero lag but an HONEST, MEASURED lag -- because a delayed
 * diffusive coupling needs more gain than the zero-delay one measured on the
 * host (test_couple.c C5 finds g_c ~ 0.5 at zero lag), and a run that assumes
 * the host threshold would read "coupling failed" when the gain was simply
 * short.
 *
 * Hence: `clink_age_us()` and the frame-age fields in the report.  Every
 * coupled run states how stale its input actually was.
 *
 * WHY ONE-WAY IS NOT ENOUGH HERE
 *
 * The boards exchange symmetrically, so this is mutual coupling even though
 * each board only ever writes its own state.  That matters: only mutual
 * coupling makes the joint state one dynamical object.  Driving B from A alone
 * gives a copy of A (test_couple.c C8), not a third thing.
 *
 * THIS FILE IS BOARD-ONLY.  The frame format lives in main/couple_frame.c and
 * is tested on the host; everything below needs a UART and is exercised on the
 * bench, not by a host test.
 */

#pragma once

#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "chaos.h"
#include "couple_frame.h"

typedef struct {
    int      uart;

    /* --- peer ------------------------------------------------------- */
    lz_state_f_t peer;
    int          peer_valid;

    /* --- sequence tracking ------------------------------------------ */
    /* TWO counters, and they must stay separate.
     *
     * They were one field once, and the result is worth recording because it
     * looked exactly like a hardware fault: publish() used it as the outgoing
     * counter, poll() overwrote it with the peer's number, so each board's
     * numbering was dragged onto the other's and -- since the two engines step
     * at different rates -- essentially every frame arrived with a number that
     * was not "last + 1".  The report read gap == got with rejected == 0 and
     * oversize == 0: frames arriving perfectly, every one of them blamed for a
     * loss that never happened.  A bookkeeping bug wearing a wire fault's
     * clothes. */
    uint8_t  seq_tx;     /* our own outgoing counter, free-running        */
    uint8_t  seq_rx;     /* last sequence number received from the peer   */
    int      have_seq;   /* seq_rx holds a value                          */

    /* --- statistics ------------------------------------------------- */
    uint32_t sent;
    uint32_t got;        /* frames accepted                       */
    uint32_t rejected;   /* bad magic or bad CRC                  */
    uint32_t gaps;       /* accepted frames whose seq skipped     */
    uint32_t oversize;   /* bytes dropped while re-synchronising  */

    /* --- timing ----------------------------------------------------- */
    int64_t t_last_rx;   /* esp_timer us, 0 until the first frame  */
    int64_t age_max_us;  /* worst observed staleness, this session */

    /* --- inter-frame histogram, sampled in the ENGINE task -----------
     *
     * `age` alone cannot answer "how stale is the peer, really": it is read by
     * the reporter, and the reporter's log burst (7 lines on a 115200 console
     * = ~70 ms) is itself what stalls the engine.  Every age sample taken from
     * the reporter lands inside that stall and reports the stall, not the
     * steady state.  These buckets are filled in clink_poll(), i.e. in the
     * engine task, between frames, so they describe the running system.
     *
     * Bucket edges are set around the nominal frame period (0.56 ms at the
     * ~1.8 kHz exchange rate), so bucket 0 means "peer younger than one
     * frame" and anything above bucket 2 is already a multi-frame gap. */
    uint32_t iv_hist[6];  /* <0.8ms, <2ms, <5ms, <20ms, <60ms, >=60ms */
    uint32_t iv_n;        /* intervals recorded                            */
    int64_t  iv_sum_us;   /* sum, for the mean                             */

    /* --- receive state (internal) ----------------------------------- */
    uint8_t rxwin[CFRAME_LEN];
    uint8_t rxfill;
} clink_t;

/* Opens UART `uart` on the given pins with a TX ring buffer, so publishing
 * never blocks the engine.  Returns ESP_OK, or an error if the driver is
 * already installed (the console owns UART0; this is expected to be UART1). */
esp_err_t clink_open(clink_t *l, int uart, int tx, int rx, uint32_t baud);

/* Sends one frame.  Non-blocking in practice: uart_write_bytes only copies
 * into the driver's ring buffer.  Returns 1 if the frame was queued, 0 if the
 * ring was full (which counts as a dropped frame, and stays visible in `sent`
 * versus what the peer sees). */
int clink_publish(clink_t *l, const lz_state_f_t *s);

/* Drains whatever has arrived and updates `peer` if a valid frame landed.
 * Returns 1 when `peer` was refreshed by this call, 0 otherwise.
 *
 * Never blocks.  A board that blocks here to wait for its partner would stop
 * being a chaotic system and start being a synchronous one for reasons that
 * have nothing to do with the coupling -- the worst possible artefact for this
 * experiment. */
int clink_poll(clink_t *l);

/* Microseconds since the last accepted frame, or -1 if none has ever arrived.
 * This is the number the coupled run must report. */
int64_t clink_age_us(const clink_t *l);

/* One-line status for the reporter.  Writes into `buf`, always NUL-terminated,
 * truncated if necessary. */
void clink_report(const clink_t *l, char *buf, size_t n);
