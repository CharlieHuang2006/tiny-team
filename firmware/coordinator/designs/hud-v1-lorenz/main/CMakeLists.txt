idf_component_register(
    SRCS "main.c"
         "display/lcd.c"
         "display/gfx.c"
         "boot_anim.c"
         "hud.c"
         "core/chaos.c"
         "core/ternary.c"
         "core/tri_quant.c"
         "core/couple.c"
         "core/couple_frame.c"
         "core/watch.c"
    INCLUDE_DIRS "."
                 "display"
                 "core"
    REQUIRES esp_lcd driver esp_timer
)
