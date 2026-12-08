#include "boot_anim.h"

#include "lcd.h"
#include "gfx.h"
#include "core/chaos.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

/* 把 Lorenz 的 (x, y) 映射到全屏，画一步。 */
static void lz_plot(lz_state_f_t *s, uint16_t color)
{
    int px = (int)((s->x + 25.0f) / 50.0f * (LCD_W - 1));
    int py = (int)((s->y + 35.0f) / 70.0f * (LCD_H - 1));
    gfx_pixel(px, py, color);
}

void boot_anim_run(void)
{
    /* 阶段 0：全黑，屏还没点亮时的静默。 */
    gfx_fill(COL_BG);
    lcd_flush();
    vTaskDelay(pdMS_TO_TICKS(120));

    /* 阶段 1：信号黄扫描线，自上而下扫过。 */
    for (int y = 0; y < LCD_H; y += 3) {
        gfx_fill(COL_BG);
        gfx_line(0, y, LCD_W - 1, y, COL_SIG);
        lcd_flush();
        vTaskDelay(pdMS_TO_TICKS(6));
    }

    /* 阶段 2：品牌逐字点亮（青/琥珀交替）+ 副标题。 */
    static const char *brand = "TRIMATRIX";
    int bx = (LCD_W - gfx_text_w(brand, 3)) / 2;
    int by = 30;
    gfx_fill(COL_BG);
    for (int i = 0; brand[i]; i++) {
        char c[2] = { brand[i], 0 };
        gfx_text(bx + i * 6 * 3, by, c, (i & 1) ? COL_AMBER : COL_CYAN, 3);
        lcd_flush();
        vTaskDelay(pdMS_TO_TICKS(70));
    }
    const char *sub = "TERNARY CHAOS UNIT";
    gfx_text((LCD_W - gfx_text_w(sub, 1)) / 2, by + 24, sub, COL_MUTED, 1);
    lcd_flush();
    vTaskDelay(pdMS_TO_TICKS(350));

    /* 阶段 3：切角面板框 + 自检进度条。 */
    static const char *checks[] = { "CORE", "TRI QUANT", "WATCH", "LCD" };
    const int bar_x = 24, bar_y = 78, bar_w = LCD_W - 48, bar_h = 8;
    for (int k = 0; k < 4; k++) {
        gfx_fill(COL_BG);
        gfx_rect(20, 20, LCD_W - 40, LCD_H - 40, COL_PLATE);
        gfx_line(20, 20, LCD_W - 21, 20, COL_SIG);   /* 顶部信号黄描边 */
        gfx_text((LCD_W - gfx_text_w(checks[k], 2)) / 2, 44, checks[k], COL_TEXT, 2);
        gfx_rect(bar_x, bar_y, bar_w, bar_h, COL_MUTED);
        gfx_fill_rect(bar_x + 1, bar_y + 1, (bar_w - 2) * (k + 1) / 4, bar_h - 2, COL_SIG);
        lcd_flush();
        vTaskDelay(pdMS_TO_TICKS(220));
    }

    /* 阶段 4：Lorenz 吸引子（琥珀蝴蝶）作为「内核启动」。 */
    gfx_fill(COL_BG);
    {
        lz_state_f_t s;
        lz_init_f(&s, 1.0f, 1.0f, 1.0f);
        for (int i = 0; i < 900; i++) {
            lz_step_f(&s, 0.004f);
            lz_plot(&s, COL_AMBER);
            if ((i & 15) == 0) {
                lcd_flush();
                vTaskDelay(pdMS_TO_TICKS(8));
            }
        }
        lcd_flush();
    }
    vTaskDelay(pdMS_TO_TICKS(250));

    /* 阶段 5：INIT OK，短暂停留后交给主界面。 */
    gfx_fill(COL_BG);
    gfx_rect(20, 20, LCD_W - 40, LCD_H - 40, COL_PLATE);
    gfx_line(20, 20, LCD_W - 21, 20, COL_SIG);
    const char *ok = "INIT OK";
    gfx_text((LCD_W - gfx_text_w(ok, 2)) / 2, 52, ok, COL_SIG, 2);
    gfx_fill_rect((LCD_W - 24) / 2, 78, 24, 6, COL_SIG);
    lcd_flush();
    vTaskDelay(pdMS_TO_TICKS(400));
}
