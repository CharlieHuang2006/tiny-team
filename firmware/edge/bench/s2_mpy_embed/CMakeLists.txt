# ESP-IDF component around the generated MicroPython embed package (ports/embed).
#
# S2-10 moved this directory into the firmware repository: it used to be staged
# into ~/esp/mpy-build/embed-sandbox/s2_mpy_embed by build_embed_pkg.sh, so the
# runner that S2-09 committed (5d5eb7e) could not be reproduced from the repo
# (Gary's S2-09 finding 2).  It now lives at edge/bench/s2_mpy_embed and is
# passed with
#   -DEXTRA_COMPONENT_DIRS=<this directory> -DS2_MPY_PKG=<package>
# to an IDF build of edge/bench -- not under bench/components/, so every other
# build (judge, black box, T-17) stays untouched by an interpreter it does not
# need.  The generated package itself is still produced by
# code/mpy_sandbox/build_embed_pkg.sh and is not committed.

# The component-requirements pass runs component CMakeLists in a separate
# `cmake -P` process that only carries build properties, so a -D cache
# variable is not visible there.  The environment is, hence S2_MPY_PKG comes
# from the environment (build_mpy_app.sh exports it).
if(NOT DEFINED S2_MPY_PKG)
    if(DEFINED ENV{S2_MPY_PKG})
        set(S2_MPY_PKG "$ENV{S2_MPY_PKG}")
    endif()
endif()

if(NOT DEFINED S2_MPY_PKG)
    message(FATAL_ERROR "S2_MPY_PKG must point at the generated embed package")
endif()

file(GLOB S2_MPY_SRC
    "${S2_MPY_PKG}/py/*.c"
    "${S2_MPY_PKG}/port/*.c"
    "${S2_MPY_PKG}/shared/runtime/*.c")

idf_component_register(
    SRCS ${S2_MPY_SRC} "s2_mpy_glue.c" "s2_task.c" "s2_task_lib.c"
    INCLUDE_DIRS "include"
    PRIV_INCLUDE_DIRS "${S2_MPY_PKG}" "${S2_MPY_PKG}/port"
    PRIV_REQUIRES esp_timer heap esp_system
    WHOLE_ARCHIVE)

# embed_util.c defines __assert_func when NDEBUG is absent, which collides with
# newlib's (IDF links -u __assert_func).  MicroPython's own release builds also
# pass -DNDEBUG, so compile the embed package as release.
target_compile_definitions(${COMPONENT_LIB} PRIVATE NDEBUG)

# The bench main does not call the interpreter yet (that is S2-09), and
# --gc-sections would therefore drop every MicroPython section even with
# --whole-archive.  Keep the S2-09 entry point as a link root so the measured
# app size includes the full compile-and-execute path.
target_link_options(${COMPONENT_LIB} INTERFACE "-Wl,--undefined=s2_mpy_exec")

