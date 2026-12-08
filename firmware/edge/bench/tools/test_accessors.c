/*
 * test_accessors -- the two read-only views the ledger fills its records from.
 *
 * test_watch.c pins what the rules do and its output is the M1 baseline, byte
 * for byte, so these checks live in their own binary.  The stakes are different
 * anyway: a wrong rule shows up as a missing alarm, but a wrong *scale* in a
 * getter shows up as a plausible number inside a record that is supposed to be
 * evidence -- and nothing compares it against anything, so it would stay wrong.
 *
 * Build & run:
 *   cc -Wall -Wextra -O2 -std=gnu99 -Imain -o /tmp/test_accessors \
 *      main/watch.c main/tri_quant.c main/ternary.c main/chaos.c \
 *      bench/tools/test_accessors.c -lm
 *   /tmp/test_accessors
 */
#include <stdio.h>
#include <string.h>

#include "chaos.h"
#include "ternary.h"
#include "tri_quant.h"
#include "watch.h"

static int g_pass;
static int g_fail;

static void check(const char *what, int ok)
{
    if (ok) {
        g_pass++;
    } else {
        g_fail++;
        printf("  FAIL %s\n", what);
    }
}

int main(void)
{
    watch_t w;

    /* A zeroed watch_t is a legal "nothing seen yet" state: the ledger asks for
     * these numbers before the first sample reaches the watcher, so both
     * getters have to survive an empty struct without dividing by zero. */
    memset(&w, 0, sizeof(w));

    printf("A1 empty: novel=%.3f deg=%u\n",
           watch_novel_ratio(&w), (unsigned)watch_deg_ratio(&w));
    check("empty: novel ratio is 0", watch_novel_ratio(&w) == 0.0);
    check("empty: deg ratio is 0", watch_deg_ratio(&w) == 0);

    /* 51 of 255 blind is exactly 20 %, and the byte scale has to be exact:
     * the host prints deg/255 as a percentage, so a rounded getter would make
     * two different amounts of blindness look identical. */
    w.blind = 51;
    w.syms  = 255;
    printf("A2 blind=51 syms=255: deg=%u\n", (unsigned)watch_deg_ratio(&w));
    check("deg: 51/255 scales to 51", watch_deg_ratio(&w) == 51);

    w.novel_hits   = 15;
    w.novel_window = 100;
    printf("A3 novel=15 window=100: ratio=%.4f\n", watch_novel_ratio(&w));
    check("novel: 15/100 is 0.15",
          watch_novel_ratio(&w) > 0.1499 && watch_novel_ratio(&w) < 0.1501);

    /* No samples this cell, but blind left over from the last one: dividing by
     * zero here would put a 0xFFFFFFFF-ish value straight into a record. */
    w.syms = 0;
    printf("A4 syms=0 blind=51: deg=%u\n", (unsigned)watch_deg_ratio(&w));
    check("deg: no samples is 0, not a division", watch_deg_ratio(&w) == 0);

    /* blind can exceed syms by one sample, because the two counters are not
     * updated atomically.  Wrapping would read as "almost nothing refused". */
    w.blind = 1000;
    w.syms  = 100;
    printf("A5 blind=1000 syms=100: deg=%u\n", (unsigned)watch_deg_ratio(&w));
    check("deg: saturates at 255", watch_deg_ratio(&w) == 255);

    printf("accessors: %d/%d pass\n", g_pass, g_pass + g_fail);
    return g_fail ? 1 : 0;
}
