/*
 * test_board_topology -- reproduce the BOARD's coupling on the host.
 *
 * WHY THIS EXISTS
 *
 * The board's topology was misread once, and the misreading was expensive: it
 * looked like one-way (R free, L driven) because R "never closes", and the
 * measured threshold seemed to contradict the host's.  Reading the publish
 * path settles it:
 *
 *   clink_publish(&s_link, &st)  is inside  if (e->id == 'L')
 *   -> a board transmits ITS OWN L, never R
 *   -> the peer field a board receives IS the other board's L
 *   -> the coupling term is applied only to L
 *
 * so the real structure is
 *
 *      L_A <-> L_B   mutual, through the UART, zero-order held between frames
 *      R_A, R_B      free  -- the control arm, untouched by design
 *
 * and resid = |L_A - L_B|.  That is the SAME topology as test_couple.c C5
 * (mutual, one_way = 0), NOT the one-way form of C8.
 *
 * The only board-specific ingredient is the hold: a peer snapshot arrives once
 * per CONFIG_BENCH_COUPLE_EVERY (16) iterations of STRIDE (5) steps = 80 steps
 * = 0.8 time units at dt = 0.01.  This file adds exactly that and nothing else.
 *
 * MEASURED (host, dt = 0.01, hold 80 steps):
 *
 *      g = 0.05 -> 1.999e+01     g = 0.20 -> 2.073e-05
 *      g = 0.10 -> 2.104e+01     g = 0.25 -> 1.379e-05
 *      g = 0.15 -> 0             g = 0.30 -> 0
 *                               g = 0.50 -> 4.046e-06
 *
 * Compare the board, same g, same dt:
 *
 *      g = 0.10 -> 2.5e+01 (lost)   g = 0.25 -> 9.772e-06
 *                                   g = 0.50 -> 1.195e-05
 *                                   g = 1.00 -> 1.379e-05
 *
 * The thresholds agree to within the sweep resolution (0.10-0.15 host,
 * 0.10-0.25 board).  Nothing exotic happens on the wire.
 *
 * Build:
 *   cc -O2 -std=gnu99 -Wall -Wextra -Werror -I main \
 *      -o /tmp/test_board_topology main/chaos.c bench/tools/test_board_topology.c -lm
 */

#include <math.h>
#include <stdio.h>

#include "chaos.h"

static int fails;

static void chk(const char *what, int ok)
{
    printf("  %s  %s\n", ok ? "ok  " : "FAIL", what);

    if (!ok) {
        fails++;
    }
}

/* Mean |a - b| over the last N steps, after SETTLE steps of transient. */
static double resid_at(float g, float dt, int hold, int settle, int n)
{
    lz_state_f_t a, b, ha, hb;

    lz_init_f(&a, 1.0f, 1.0f, 1.0f);
    lz_init_f(&b, 1.0f, 1.0f, 1.01f);
    ha = a;
    hb = b;

    int    ctr = 0;
    double acc = 0.0;

    for (int k = 0; k < settle + n; k++) {
        /* Refresh the held snapshots once per "frame", BEFORE stepping: on the
         * board clink_poll() also runs before the step loop. */
        if ((ctr++ % hold) == 0) {
            ha = a;
            hb = b;
        }
        lz_step_f_coupled(&a, &hb, dt, g);
        lz_step_f_coupled(&b, &ha, dt, g);

        if (k >= settle) {
            const float dx = a.x - b.x;
            const float dy = a.y - b.y;
            const float dz = a.z - b.z;

            acc += (double)(dx * dx + dy * dy + dz * dz);
        }
    }
    return sqrt(acc / (double)n);
}

int main(void)
{
    const float dt   = 0.01f;
    const int   hold = 80;      /* 16 iterations x STRIDE 5 */
    const int   settle = 56000;
    const int   n      = 4000;

    printf("board topology on the host: mutual L<->L, hold %d steps, dt=%.2f\n",
           hold, (double)dt);
    printf("       g      resid\n");

    static const float gs[] = { 0.05f, 0.10f, 0.15f, 0.20f, 0.25f, 0.30f, 0.50f };
    double r[sizeof(gs) / sizeof(gs[0])];

    for (int i = 0; i < (int)(sizeof(gs) / sizeof(gs[0])); i++) {
        r[i] = resid_at(gs[i], dt, hold, settle, n);
        printf("       %-4.2f  %.3e\n", (double)gs[i], r[i]);
    }

    /* The two claims the board relies on, stated as a test rather than a
     * memory of what the numbers were. */
    chk("T1  below threshold the pair stays apart (g=0.10)",
        r[1] > 1.0);
    chk("T2  above threshold the pair merges (g=0.25)",
        r[4] < 1e-4);
    chk("T3  merge is 5+ orders below the independent residual",
        r[1] / (r[4] > 0.0 ? r[4] : 1e-30) > 1e5);
    chk("T4  the hold does not create a spurious merge at g=0.05",
        r[0] > 1.0);

    printf("%d failed\n", fails);
    return fails ? 1 : 0;
}
