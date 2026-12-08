/* ESP-IDF embed configuration: the same shared sandbox header as the unix
 * model.  Included from the generated package directory; the component adds
 * -I<package> so <port/mpconfigport_common.h> resolves. */
#include <port/mpconfigport_common.h>
#include "sandbox_config.h"

/* The embed port has no unix/esp port header to define this; sys.platform is
 * the only place it shows, and tasks cannot import sys. */
#define MICROPY_PY_SYS_PLATFORM "esp32"

/* shared/runtime/gchelper_generic.c has no Xtensa register-capture path and
 * errors out unless the setjmp fallback is selected.  The ESP32 port normally
 * compiles its own gccollect.c; the embed package does not carry it. */
/* Same choice as ports/esp32/mpconfigport.h:20: use setjmp for nlr on Xtensa.
 * The hand-written nlrxtensa.c inflates to a direct `j nlr_push_tail`, which
 * cannot be encoded once the app is big ("dangerous relocation: j"). */
#define MICROPY_NLR_SETJMP (1)
#define MICROPY_GCREGS_SETJMP (1)
