#!/bin/sh
# Generate the self-contained MicroPython embed package (ports/embed) with the
# shared sandbox config, then stage the ESP-IDF component next to it.
#
#   ./build_embed_pkg.sh [out-dir]
#
# Output: ~/esp/mpy-build/embed-sandbox/package  (sources, not committed)
#         ~/esp/mpy-build/embed-sandbox/component (CMakeLists + glue)
#
# The package is generated with the host compiler: that step only produces
# headers (qstr table, module table), which do not depend on the target.  The
# actual compile for Xtensa happens inside the ESP-IDF build (build_mpy_app.sh).
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
MPY=${MICROPYTHON_TOP:-$HOME/esp/micropython}
OUT=${1:-$HOME/esp/mpy-build/embed-sandbox}

[ -d "$MPY/ports/embed" ] || { echo "no MicroPython tree at $MPY" >&2; exit 1; }

mkdir -p "$OUT"
cp "$HERE/sandbox_config.h" "$OUT/sandbox_config.h"
cp "$HERE/embed/mpconfigport.h" "$OUT/mpconfigport.h"

# One blocking build (E046).  -Wno-error: same Apple-clang sign-compare warning
# as the unix build; upstream source untouched.  cwd must be the directory that
# holds mpconfigport.h -- that is how ports/embed/embed.mk is designed.
(
    cd "$OUT" && \
    make -f "$MPY/ports/embed/embed.mk" \
        MICROPYTHON_TOP="$MPY" \
        BUILD="$OUT/build" \
        PACKAGE_DIR="$OUT/package" \
        CFLAGS_EXTRA="-Wno-error"
)

# The packaged sources include <mpconfigport.h> by name; ports/embed expects it
# in the compilation -I search path.  Put the config (and the shared header it
# includes) inside the package so the IDF component needs only one -I.
cp "$OUT/mpconfigport.h" "$OUT/package/mpconfigport.h"
cp "$OUT/sandbox_config.h" "$OUT/package/sandbox_config.h"

# The packaged port/mphalport.c prints with printf.  The component supplies its
# own mp_hal_stdout_tx_strn_cooked (line-buffered, CRLF) plus the tick/delay
# glue, so drop the packaged one to avoid a duplicate symbol.
rm -f "$OUT/package/port/mphalport.c"

# py/modmicropython.c calls mp_hal_set_interrupt_char() but no header in the
# embed port declares it (ports/unix and ports/esp32 do).  Declare it in the
# port header that py/mphal.h pulls in, instead of patching core sources.
cat >> "$OUT/package/port/mphalport.h" <<'EOF'
int mp_hal_stdin_rx_chr(void);
void mp_hal_set_interrupt_char(int c);
EOF

mkdir -p "$OUT/s2_mpy_embed"
# S2-09: the component carries the task runner (s2_task.c), the platform-free
# frame assembler (s2_task_lib.c) and the public header.
# S2-10: it no longer gets staged from here -- it lives in the firmware
# repository at $HOME/esp/mini-team/edge/bench/s2_mpy_embed, so the build a
# ticket reports is the tree that is committed (Gary's S2-09 finding 2).
REPO_COMPONENT=${S2_MPY_COMPONENT:-$HOME/esp/mini-team/edge/bench/s2_mpy_embed}
[ -f "$REPO_COMPONENT/s2_task.c" ] || {
    echo "component missing in the firmware repo: $REPO_COMPONENT" >&2
    exit 1
}
echo "COMPONENT=$REPO_COMPONENT"

echo "PACKAGE=$OUT/package"
echo "COMPONENT=$OUT/s2_mpy_embed"
ls "$OUT/package" | tr '\n' ' '
echo
