/* S2-08 task sandbox: the one configuration file both models are built from.
 *
 *   unix-port reference model  -> mpy_sandbox/unix_variant/mpconfigvariant.h
 *   ESP-IDF embed component    -> mpy_sandbox/embed/mpconfigport.h
 *
 * "Same sandbox on both sides" is therefore a fact about this file, not a
 * promise.  Each #define below says *why* it is there; 框架.md §3 mirrors the
 * table and the board implementation notes.
 */
#ifndef S2_MPY_SANDBOX_CONFIG_H
#define S2_MPY_SANDBOX_CONFIG_H

/* Core level, not MINIMUM: the unix port's main.c / unix_mphal.c use the REPL
 * helpers and MP_STATE_VM(mp_kbd_exception) unconditionally, so MINIMUM does
 * not compile (S2-08 build log).  Everything below is still explicit. */
#define MICROPY_CONFIG_ROM_LEVEL                (MICROPY_CONFIG_ROM_LEVEL_CORE_FEATURES)
#define MICROPY_KBD_EXCEPTION                   (1)

/* No REPL in the sandbox.  The unix model re-enables it for itself only,
 * because ports/unix/main.c needs mp_repl_get_ps1(); see build_unix_model.sh. */
#define MICROPY_HELPER_REPL                     (0)

/* A task arrives as source text, so the compiler must be present. */
#define MICROPY_ENABLE_COMPILER                 (1)
#define MICROPY_ENABLE_GC                       (1)
#define MICROPY_PY_GC                           (1)
#define MICROPY_PY_SYS                          (1)

/* No float anywhere (board is single-precision; bank is int/str only).
 * With FLOAT=0 a float literal is a compile error and `/` cannot produce one. */
#define MICROPY_PY_BUILTINS_FLOAT               (0)
#define MICROPY_PY_BUILTINS_COMPLEX             (0)
#define MICROPY_PY_BUILTINS_BYTEARRAY           (0)
#define MICROPY_PY_BUILTINS_MEMORYVIEW           (0)

/* exec/eval stay compiled in for the trusted runner only; the lockdown
 * removes them from the namespace the task resolves names in.  compile and
 * execfile are not built at all (nothing needs them). */
#define MICROPY_PY_BUILTINS_EVAL_EXEC           (1)
#define MICROPY_PY_BUILTINS_COMPILE             (0)
#define MICROPY_PY_BUILTINS_EXECFILE            (0)
#define MICROPY_PY_BUILTINS_INPUT               (0)
#define MICROPY_PY_BUILTINS_HELP                (0)

/* `import x` compiles to a call to mp_import_name(), which consults
 * mp_module_builtins_override_dict before falling back to
 * mp_builtin___import__ (py/runtime.c:1538).  Writing to the builtins module
 * fills that dict (py/objmodule.c:91), so a raising __import__ there blocks
 * import without patching the tagged core.  Requires ROM level >= EXTRA from
 * the default definition, hence the explicit 1. */
#define MICROPY_CAN_OVERRIDE_BUILTINS           (1)

/* Recursion is bounded by the C-stack guard; 1.29 has no
 * sys.setrecursionlimit (checked: no such symbol in py/ or shared/). */
#define MICROPY_STACK_CHECK                     (1)

/* exc_line in the reply needs source line numbers; at CORE they default off,
 * which makes every traceback say `File "<string>", in f` with no number. */
#define MICROPY_ENABLE_SOURCE_LINE               (1)

/* Nothing that can reach hardware, the network, the filesystem or threads. */
#define MICROPY_PY_MACHINE                      (0)
#define MICROPY_PY_NETWORK                      (0)
#define MICROPY_PY_SOCKET                       (0)
#define MICROPY_PY_OS                           (0)
#define MICROPY_PY_IO                           (0)
#define MICROPY_PY_VFS                          (0)
#define MICROPY_PY_THREAD                       (0)
#define MICROPY_PY_SELECT                       (0)
#define MICROPY_PY_TERMIOS                      (0)
#define MICROPY_PY_FFI                          (0)
#define MICROPY_PY_BTREE                        (0)
#define MICROPY_PY_SSL                          (0)
#define MICROPY_PY_UCTYPES                      (0)

/* No json module: json.loads drags in io.StringIO, and io is on the ban
 * list.  The wire payload is therefore a Python literal (框架.md §4), which
 * both sides can parse by compiling it.  base64 on the wire is done by the
 * board's existing C helper, not by a Python module. */
#define MICROPY_PY_JSON                         (0)
#define MICROPY_PY_BINASCII                     (0)

/* time: only ticks_* are wanted (per-case ms).  sleep* are removed as
 * attributes by the lockdown, and `import time` is blocked anyway. */
#define MICROPY_PY_TIME                         (1)
#define MICROPY_PY_TIME_GMTIME_LOCALTIME_MKTIME  (0)
#define MICROPY_PY_TIME_TIME_TIME_NS            (0)

/* Slices and basic str methods are used by the bank (strip, split).  Step
 * slices (s[::-1]) are not implemented by MicroPython at any config level;
 * that is a semantic difference recorded in 框架.md §8, and the bank avoids
 * them.  f-strings are on so派活 can use them; int.bit_length is not. */
#define MICROPY_PY_BUILTINS_SLICE                (1)
#define MICROPY_PY_BUILTINS_STR_UNICODE          (1)
#define MICROPY_PY_FSTRINGS                      (1)

/* 32-bit vs 64-bit: on the board a small int is 31-bit, so the bank's legal
 * 1073741824 (2**30, |x| < 2**31) would be a lexer error ("number too big")
 * while the 64-bit unix model accepts it.  Long ints make the two agree.
 *
 * S2-10 correction (Gary's S2-09 finding 1): this used to say LONGLONG for
 * both sides, but the model was built before that line existed and kept
 * overflowing at 2**62.  LONGLONG cannot simply be switched on for the host:
 * objint_longlong.c:372 asserts `sizeof(mp_uint_t) == 4` inside int.to_bytes,
 * which is a negative array size on a 64-bit Mac (build log
 * S2-10-unix-build-lonlong-fail.log).  The model therefore uses MPZ, whose
 * small ints are already 63-bit, so both sides accept exactly the same
 * *int64* range: [-2**63, 2**63-1].  Above that the model can keep going and
 * the board cannot -- one documented difference (框架.md §8), measured by the
 * S2-10 boundary probe instead of being papered over. */
#if defined(__xtensa__) || defined(__XTENSA__) || defined(ESP_PLATFORM)
#define MICROPY_LONGINT_IMPL                     (MICROPY_LONGINT_IMPL_LONGLONG)
#else
#define MICROPY_LONGINT_IMPL                     (MICROPY_LONGINT_IMPL_MPZ)
#endif

#endif /* S2_MPY_SANDBOX_CONFIG_H */
