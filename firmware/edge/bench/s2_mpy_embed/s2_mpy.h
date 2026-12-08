#ifndef S2_MPY_H
#define S2_MPY_H

/* Minimal API of the embedded sandbox interpreter (S2-08; used by S2-09).
 *
 * s2_mpy_init()  allocates the fixed PSRAM GC heap and starts MicroPython.
 *                Returns 0, or -1 when the PSRAM heap cannot be allocated
 *                (the sandbox refuses to run on the internal heap).
 * s2_mpy_exec()  compiles and runs one source string.  Exceptions are printed
 *                by MicroPython, not returned -- S2-09's runner will use
 *                mp_parse/mp_compile directly for a structured verdict.
 */
int s2_mpy_init(void);
int s2_mpy_exec(const char *src);
void s2_mpy_deinit(void);

#endif
