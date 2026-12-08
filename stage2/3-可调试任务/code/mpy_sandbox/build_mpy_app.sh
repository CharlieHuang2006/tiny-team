#!/bin/bash
# Build "S2 bench firmware + embedded MicroPython" in a NEW build directory.
# Compiles only; never flashes, never resets a board.
#
#   ./build_mpy_app.sh B     -> ~/esp/mini-team/edge/bench/build-s2-mpy-B
#   ./build_mpy_app.sh A     -> .../build-s2-mpy-A
#
# The bench tree is not modified: the MicroPython component is supplied via
# EXTRA_COMPONENT_DIRS and the sdkconfig lives inside the new build directory.
# py3.15 venv is put back at the front of PATH first (_通用.md ESP-IDF pitfall:
# export.sh activates py3.14, but these builds are configured for 3.15).
set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
BOARD=${1:?usage: build_mpy_app.sh A|B}
case "$BOARD" in
    A|B) ;;
    *) echo "board must be A or B" >&2; exit 2 ;;
esac

MPY=${MICROPYTHON_TOP:-$HOME/esp/micropython}
# S2-10: the runner component lives in the firmware repo now (Gary's S2-09
# finding 2), so the build reproduces from the tree that is committed.
CMP=${S2_MPY_COMPONENT:-$HOME/esp/mini-team/edge/bench/s2_mpy_embed}
PKG=${S2_MPY_PKG:-$HOME/esp/mpy-build/embed-sandbox/package}
BENCH=${S2_BENCH:-$HOME/esp/mini-team/edge/bench}
BUILD="$BENCH/build-s2-mpy-$BOARD"

[ -f "$CMP/CMakeLists.txt" ] || { echo "component not staged: $CMP" >&2; exit 1; }
[ -d "$PKG/py" ] || { echo "package not generated: $PKG" >&2; exit 1; }
[ -d "$BENCH" ] || { echo "bench tree missing: $BENCH" >&2; exit 1; }

# shellcheck disable=SC1091
. "$HOME/esp/esp-idf/export.sh" >/dev/null 2>&1
export PATH="$HOME/.espressif/python_env/idf5.3_py3.15_env/bin:$PATH"

# Reproduce each board's existing S2 defaults exactly (checked against
# build-s2-judge-A / build-s2-judge2-B CMakeCache):
#   B: sdkconfig.t16-edge + usb + s2bb + s2judge
#   A: sdkconfig.t16-edge + s2judge
case "$BOARD" in
    B) DEFAULTS="sdkconfig.t16-edge;sdkconfig.defaults.usb;sdkconfig.defaults.s2bb;sdkconfig.defaults.s2judge" ;;
    A) DEFAULTS="sdkconfig.t16-edge;sdkconfig.defaults.s2judge" ;;
esac

cd "$BENCH"
# S2_MPY_PKG is exported (not -D): the component-requirements pass runs in a
# separate cmake -P process that does not see cache variables.
export S2_MPY_PKG="$PKG"

# The new partition table: the CSV is staged outside this tree (the path must
# have no spaces for Kconfig), and a last defaults file switches the table
# choice.  Offsets are unchanged; only factory grows 1 MB -> 2 MB.
PART_SRC="$HERE/partitions-s2-mpy-$BOARD.csv"
PART_DST="$HOME/esp/mpy-build/partitions-s2-mpy-$BOARD.csv"
[ -f "$PART_SRC" ] || { echo "missing partition csv: $PART_SRC" >&2; exit 1; }
cp "$PART_SRC" "$PART_DST"
PART_DEFAULTS="$BUILD/s2mpy-partitions.defaults"
mkdir -p "$BUILD"
cat > "$PART_DEFAULTS" <<EOF
CONFIG_PARTITION_TABLE_CUSTOM=y
# CONFIG_PARTITION_TABLE_SINGLE_APP is not set
# CONFIG_PARTITION_TABLE_SINGLE_APP_LARGE is not set
CONFIG_PARTITION_TABLE_CUSTOM_FILENAME="$PART_DST"
CONFIG_PARTITION_TABLE_FILENAME="$PART_DST"
EOF

# One blocking build (E046).  No fullclean; the directory is new by design.
exec idf.py -B "$BUILD" \
    -DSDKCONFIG="$BUILD/sdkconfig" \
    -DSDKCONFIG_DEFAULTS="$DEFAULTS;$PART_DEFAULTS" \
    -DEXTRA_COMPONENT_DIRS="$CMP" \
    build
