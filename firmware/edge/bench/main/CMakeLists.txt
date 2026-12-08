set(srcs "bench_main.c" "oled.c" "../../core/chaos.c" "../../core/ternary.c")
set(reqs esp_driver_i2c esp_timer nvs_flash)
set(priv_reqs "")
# The USB-memory lane is compiled in only for the usb variant, so the matrix
# build keeps exactly its old component set and binary layout.
if(CONFIG_BENCH_USBMEM)
    # ledger.c owns the record format and the hash chain, and it is compiled
    # into the host tests from the same file: one implementation, two readers
    # (the firmware and mem_dump.py) that must agree byte for byte.
    list(APPEND srcs "usb_mem.c" "ledger.c")
    list(APPEND reqs usb fatfs esp_driver_gpio usb_host_msc)
    # S2-01 probe: the same payload/compare code the host test compiles, so
    # "a clean 4 KB round trip" is defined in one place and tested on a Mac.
    if(CONFIG_BENCH_S2_PROBE)
        list(APPEND srcs "s2_probe.c")
    endif()
    # S2-03 black-box lane: bb_rec.c is shared with the host vector test.
    if(CONFIG_BENCH_BB)
        # S2-10: mt_final.c parses the coordinator's paired A/B result (MTF),
        # writes it as source=5 and answers the receipt.  Only the record
        # writer needs it, so it rides with the black-box lane.
        list(APPEND srcs "bb_rec.c" "bb_store.c" "mt_final.c")
    endif()
endif()

# The watcher lane (M1): a second observer of the engines' own trajectory.
if(CONFIG_BENCH_WATCH)
    list(APPEND srcs "watch_esp.c" "../../core/watch.c" "../../core/tri_quant.c")
endif()

# esp_driver_uart is declared UNCONDITIONALLY, and that is not laziness.
#
# The component dependency graph is built on the FIRST configure pass, which
# runs before sdkconfig exists -- at that moment CONFIG_BENCH_COUPLE is empty.
# A requirement declared inside `if(CONFIG_BENCH_COUPLE)` is therefore invisible
# when the graph is formed; __component_set_dependencies drops it through its
# `if(req IN_LIST build_component_targets)` guard, and the second pass cannot
# put it back.  The symptom is a maddening error -- "esp_driver_uart is not in
# the requirements list of main" -- printed at a line where it plainly is.
# Verified by dumping the target: link= listed esp_driver_i2c and esp_timer but
# never esp_driver_uart, before and after a full clean rebuild.
#
# The cost of declaring it always is nil: it is already in every existing build
# (build-usb, build-watch and build-m2b all carry it), and with
# CONFIG_BENCH_COUPLE=n nothing references the UART symbols, so
# -ffunction-sections plus --gc-sections emit no code for it.
list(APPEND priv_reqs esp_driver_uart)

# esp_wifi/esp_netif are declared UNCONDITIONALLY for the same reason as
# esp_driver_uart above: the dependency graph is built before sdkconfig exists,
# so a requirement declared inside `if(CONFIG_BENCH_MESH)` is invisible on the
# first configure pass.  With CONFIG_BENCH_MESH=n nothing references the Wi-Fi
# symbols, so --gc-sections emits no code for them.
list(APPEND priv_reqs esp_wifi esp_netif)

# The two-unit lane: this board's engine L coupled to a second board's over
# UART1.  couple.c and couple_frame.c are platform-free and are compiled into
# the host tests from these same files, so the code that proves the maths is
# the code that runs on the board.
if(CONFIG_BENCH_COUPLE)
    list(APPEND srcs "couple_link.c" "../../core/couple.c"
                    "../../core/couple_frame.c")
endif()

# The wireless mini-team lane: joins the ESP-MESH as a child and runs a TinyML
# over the ternary stream.  Same discipline as the couple lane: mesh.c/tinyml.c
# are new platform-glue files, the ternary core is untouched.
if(CONFIG_BENCH_MESH)
    # T-16: espnow_link.c replaces mesh.c (same four functions; mesh.c stays in
    # the tree, uncompiled, so the transport can be swapped back in one line).
    list(APPEND srcs "espnow_link.c" "tinyml.c")
    # ../../core/coded_op.c is the harness compute (mv / crc).  It is compiled
    # into the Mac host tests from this same path, so the board and the tests
    # share one implementation -- the reason ledger.c and couple.c are listed
    # the same way in their lanes.
    list(APPEND srcs "../../core/coded_op.c")
endif()

# S2-05: the answer-card judge.  judge_lib.c is platform-free and needs the
# sha256/crc from ledger.c; ledger.c is otherwise linked only by the usb lane,
# so a judge build on A (which has no card) adds exactly one implementation of
# it rather than a second copy.
# S2-07 adds judge_final.c (the final-judgement frame / record payload /
# receipt / dedup, all platform-free).  Only B writes such a record, so on A the
# file is compiled but never called; keeping it in both builds means the host
# test and both firmwares run one implementation of the format.
if(CONFIG_BENCH_JUDGE)
    list(APPEND srcs "judge.c" "judge_lib.c" "judge_final.c")
    if(NOT CONFIG_BENCH_USBMEM)
        list(APPEND srcs "ledger.c")
    endif()
endif()

idf_component_register(
    SRCS ${srcs}
    INCLUDE_DIRS "." "../../core"
    REQUIRES ${reqs}
    PRIV_REQUIRES ${priv_reqs} mbedtls)

# Per-region cycle accounting for the observer's hot path.  It costs a few
# cycles per region, so it is a diagnostic switch, not a default: comment this
# block out to measure the watcher's clean throughput.  (It was used to produce
# the p= column in the design doc's §7 second round; the shipped watcher runs
# without it at 794 cycles/sample rather than 840.)
#if(CONFIG_BENCH_WATCH)
#    target_compile_definitions(${COMPONENT_LIB} PRIVATE WATCH_PROFILE=1)
#endif()


