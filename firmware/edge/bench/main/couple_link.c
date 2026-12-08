#include <stdio.h>
#include <string.h>

#include "driver/uart.h"
#include "esp_timer.h"

#include "couple_link.h"

esp_err_t clink_open(clink_t *l, int uart, int tx, int rx, uint32_t baud)
{
    memset(l, 0, sizeof(*l));
    l->uart = uart;

    const uart_config_t cfg = {
        .baud_rate  = (int)baud,
        .data_bits  = UART_DATA_8_BITS,
        .parity     = UART_PARITY_DISABLE,
        .stop_bits  = UART_STOP_BITS_1,
        .flow_ctrl  = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };

    esp_err_t err = uart_driver_install(uart, 512, 512, 0, NULL, 0);

    if (err != ESP_OK) {
        /* Already installed.  Not fatal -- but it means somebody else owns the
         * port, and silently sharing a UART between the console and the
         * coupling link would produce frames that look like corruption. */
        return err;
    }

    err = uart_param_config(uart, &cfg);
    if (err == ESP_OK) {
        err = uart_set_pin(uart, tx, rx, UART_PIN_NO_CHANGE, UART_PIN_NO_CHANGE);
    }
    return err;
}

int clink_publish(clink_t *l, const lz_state_f_t *s)
{
    uint8_t buf[CFRAME_LEN];

    if (!cframe_state_finite(s)) {
        /* Never put a non-finite state on the wire: the peer would refuse it
         * anyway, but sending it wastes the frame slot and hides the real
         * problem (the local integrator has already gone bad). */
        return 0;
    }

    const cframe_t f = {
        .seq = l->seq_tx,
        .s   = *s,
    };

    cframe_encode(&f, buf);
    l->seq_tx++;

    const int w = uart_write_bytes(l->uart, (const char *)buf, CFRAME_LEN);

    if (w == CFRAME_LEN) {
        l->sent++;
        return 1;
    }
    return 0;
}

static int iv_bucket(int64_t us)
{
    if (us < 800)   return 0;   /* within one nominal frame period */
    if (us < 2000)  return 1;
    if (us < 5000)  return 2;
    if (us < 20000) return 3;
    if (us < 60000) return 4;
    return 5;
}

int clink_poll(clink_t *l)
{
    uint8_t tmp[128];
    int     got_new = 0;

    /* timeout 0: never block.  See couple_link.h -- a board that waits for its
     * partner is no longer the system under study. */
    const int n = uart_read_bytes(l->uart, tmp, sizeof(tmp), 0);

    if (n <= 0) {
        return 0;
    }

    for (int i = 0; i < n; i++) {
        const uint8_t c = tmp[i];

        /* Byte-align on the magic.  Until the first byte matches we are
         * resynchronising, and anything consumed is counted: a steady stream
         * of oversize means the two ends disagree about the frame, which is a
         * configuration error, not noise. */
        if (l->rxfill == 0 && c != CFRAME_MAGIC) {
            l->oversize++;
            continue;
        }

        l->rxwin[l->rxfill++] = c;
        if (l->rxfill < CFRAME_LEN) {
            continue;
        }

        cframe_t f;

        if (cframe_decode(l->rxwin, &f)) {
            if (l->have_seq) {
                /* A skip means frames were lost in flight.  Counted, not
                 * corrected: the coupling uses whatever arrived, and the run
                 * report says how often that happened.  Compared against the
                 * RECEIVE counter -- never the transmit one. */
                const uint8_t expect = (uint8_t)(l->seq_rx + 1u);

                if (f.seq != expect) {
                    l->gaps++;
                }
            }
            l->seq_rx    = f.seq;
            l->have_seq  = 1;
            l->peer      = f.s;
            l->peer_valid = 1;
            l->got++;

            const int64_t now = esp_timer_get_time();

            if (l->t_last_rx != 0) {
                const int64_t age = now - l->t_last_rx;

                if (age > l->age_max_us) {
                    l->age_max_us = age;
                }
                /* Recorded here, in the engine task -- see the header for why
                 * the reporter cannot measure this itself. */
                l->iv_hist[iv_bucket(age)]++;
                l->iv_n++;
                l->iv_sum_us += age;
            }
            l->t_last_rx = now;
            got_new      = 1;
        } else {
            l->rejected++;
        }
        l->rxfill = 0;
    }
    return got_new;
}

int64_t clink_age_us(const clink_t *l)
{
    if (l->t_last_rx == 0) {
        return -1;
    }
    return esp_timer_get_time() - l->t_last_rx;
}

void clink_report(const clink_t *l, char *buf, size_t n)
{
    const int64_t age = clink_age_us(l);

    /* Median bucket of the ENGINE-side histogram.  This is the number that
     * answers "how stale is the peer while the system is actually running";
     * `age` next to it is the reporter's instantaneous view and is biased high
     * by the log burst that produced this very line. */
    static const char *const lbl[6] = { "0.8ms", "2ms", "5ms", "20ms", "60ms", "60ms+" };
    uint32_t acc = 0;
    int      med = 5;

    for (int i = 0; i < 6; i++) {
        acc += l->iv_hist[i];
        if (l->iv_n && acc * 2u >= l->iv_n) {
            med = i;
            break;
        }
    }

    const long avg   = l->iv_n ? (long)(l->iv_sum_us / l->iv_n) : 0;
    const unsigned long slow = (unsigned long)(l->iv_hist[3] + l->iv_hist[4] + l->iv_hist[5]);

    snprintf(buf, n,
             "link: sent=%lu got=%lu rej=%lu gap=%lu age=%lldus max=%lldus"
             " ivavg=%ldus ivp50<%s ivslow=%lu/%lu",
             (unsigned long)l->sent, (unsigned long)l->got,
             (unsigned long)l->rejected, (unsigned long)l->gaps,
             (long long)age, (long long)l->age_max_us,
             avg, lbl[med], slow, (unsigned long)l->iv_n);
}