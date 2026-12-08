/* S2-08 ESP-IDF glue for the embedded MicroPython sandbox.
 *
 * The embed package is platform-agnostic C; this file supplies the platform
 * bits it expects (stdout, ticks, delays) and the two calls S2-09 will use:
 * s2_mpy_init() with a fixed PSRAM heap, and s2_mpy_exec().
 *
 * Heap: 256 KiB in PSRAM.  Reason: the biggest bank task returns a 64-element
 * list and the largest source is < 1 KiB; 256 KiB leaves > 100x headroom while
 * still failing a runaway allocation fast (and only inside MicroPython's GC
 * heap).  It is a compile-time constant so the size is auditable.
 */

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

#include "esp_heap_caps.h"
#include "esp_timer.h"

#include "py/mphal.h"
#include "port/micropython_embed.h"

#include "s2_mpy.h"

#ifndef S2_MPY_HEAP_BYTES
#define S2_MPY_HEAP_BYTES (256 * 1024)
#endif

static void *s2_heap;
static int s2_ready;

void mp_hal_stdout_tx_strn_cooked(const char *str, size_t len) {
    for (size_t i = 0; i < len; ++i) {
        if (str[i] == '\n') {
            putchar('\r');
        }
        putchar(str[i]);
    }
}

mp_uint_t mp_hal_ticks_ms(void) {
    return (mp_uint_t)(esp_timer_get_time() / 1000);
}

mp_uint_t mp_hal_ticks_us(void) {
    return (mp_uint_t)esp_timer_get_time();
}

mp_uint_t mp_hal_ticks_cpu(void) {
    return (mp_uint_t)esp_timer_get_time();
}

void mp_hal_delay_us(mp_uint_t us) {
    int64_t end = esp_timer_get_time() + (int64_t)us;
    while (esp_timer_get_time() < end) {
    }
}

void mp_hal_delay_ms(mp_uint_t ms) {
    mp_hal_delay_us(ms * 1000);
}

/* Referenced by micropython.kbd_intr() (py/modmicropython.c).  There is no
 * stdin path into the sandbox; the 200 ms timer uses
 * mp_sched_keyboard_interrupt() instead (框架.md §3.2). */
void mp_hal_set_interrupt_char(int c) {
    (void)c;
}

int mp_hal_stdin_rx_chr(void) {
    return 0;   /* EOF: nothing can feed the sandbox from stdin */
}

/* builtinimport.c is linked in (the compiler path keeps it) and expects the
 * port to supply filesystem hooks.  The sandbox has no filesystem at all, so
 * both refuse: this is the same answer `import` gets from the lockdown. */
#include "py/builtin.h"
#include "py/lexer.h"
#include "py/runtime.h"

mp_import_stat_t mp_import_stat(const char *path) {
    (void)path;
    return MP_IMPORT_STAT_NO_EXIST;
}

mp_lexer_t *mp_lexer_new_from_file(qstr filename) {
    (void)filename;
    mp_raise_msg(&mp_type_ImportError,
                 MP_ERROR_TEXT("no filesystem in the sandbox"));
}

int s2_mpy_init(void) {
    if (s2_ready) {
        return 0;
    }
    s2_heap = heap_caps_malloc(S2_MPY_HEAP_BYTES, MALLOC_CAP_SPIRAM);
    if (s2_heap == NULL) {
        return -1;          /* no PSRAM heap: refuse rather than use internal */
    }
    int stack_marker = 0;
    mp_embed_init(s2_heap, S2_MPY_HEAP_BYTES, &stack_marker);
    s2_ready = 1;
    return 0;
}

int s2_mpy_exec(const char *src) {
    if (s2_mpy_init() != 0) {
        return -1;
    }
    mp_embed_exec_str(src);
    return 0;
}

void s2_mpy_deinit(void) {
    if (s2_ready) {
        mp_embed_deinit();
        s2_ready = 0;
    }
}
