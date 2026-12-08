idf_component_register(
    SRCS "main.c"
         "display/lcd.c"
         "display/gfx.c"
         "boot_anim.c"
         "cosmos.c"
         "mic.c"
         "speaker.c"
         "wave_drive.c"
         "tinyml.c"
         "separation.c"
         "json_ai.c"
         "breath_led.c"
         # T-16: ESP-NOW link, same four functions as mesh.c (kept for rollback,
         # not compiled).  Swapping this one line puts the mesh transport back.
         "espnow_link.c"
         "core/chaos.c"
         "core/ternary.c"
         "core/tri_quant.c"
         "core/couple.c"
         "core/couple_frame.c"
         "core/watch.c"
         # S2-10: the double-run result frame (MTF -> B, MTX -> Mac, MTFR <- B).
         # Same file unit B writes records with and the Mac host test replays.
         "../../../edge/bench/main/mt_final.c"
         # The S3 children's compute module, from the shared edge/core tree, so
         # the coordinator answers `cc` with the same code the children run.
         "../../../edge/core/coded_op.c"
         # S2-05: the coordinator pairs the two judges' ASRs into one reply
         # with jl_pair(), the same function the host vector test replays.  One
         # implementation of the pairing rule, three readers.
         "../../../edge/bench/main/judge_lib.c"
         # S2-07: the final-judgement frame (ASF), its record payload and the
         # receipt rule -- the same file unit B and the Mac host test compile.
         "../../../edge/bench/main/judge_final.c"
         "../../../edge/bench/main/ledger.c"
    INCLUDE_DIRS "."
                 "display"
                 "core"
                 "../../../edge/core"
                 "../../../edge/bench/main"
    REQUIRES esp_lcd driver esp_driver_i2s esp_driver_dac esp_driver_ledc esp_timer esp_wifi esp_netif nvs_flash json
    PRIV_REQUIRES mbedtls
)
