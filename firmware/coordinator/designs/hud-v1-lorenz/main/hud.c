#include "hud.h"

#include "lcd.h"
#include "gfx.h"
#include "core/chaos.h"
#include "core/ternary.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include <stdio.h>
#include <math.h>

#define TITLE_H     16
#define PLOT_X      2
#define PLOT_Y      18
#define PLOT_W      120
#define PLOT_H      76
#define SYM_X       126
#define SYM_Y       18
#define SYM_W       112
#define SYM_H       76
#define DATA_Y      98

#define TRAIL_N     600
#define SYM_N       36
#define STEPS_PER_FRAME 8

#define COL_AMBER_DIM RGB565(0x5A, 0x3A, 0x1A)
#define COL_AMBER_MID RGB565(0xA6, 0x70, 0x2E)

static int16_t trail[TRAIL_N][2];
static int     trail_head, trail_count;
static uint8_t syms[SYM_N];
static int     sym_head;
static uint32_t tri_cnt[3];
static uint32_t tri_total;
static uint32_t fps;

static uint16_t tri_color(int t)
{
    if (t == 0) return COL_TRI_L;
    if (t == 2) return COL_TRI_R;
    return COL_TRI_C;
}

static void trail_push(int px, int py)
{
    trail[trail_head][0] = (int16_t)px;
    trail[trail_head][1] = (int16_t)py;
    trail_head = (trail_head + 1) % TRAIL_N;
    if (trail_count < TRAIL_N) trail_count++;
}

static void draw_plot(void)
{
    gfx_rect(PLOT_X - 1, PLOT_Y - 1, PLOT_W + 2, PLOT_H + 2, COL_PLATE);
    gfx_line(PLOT_X - 1, PLOT_Y - 1, PLOT_X + PLOT_W, PLOT_Y - 1, COL_SIG);

    for (int i = 0; i < trail_count; i++) {
        int idx = (trail_head - trail_count + i + TRAIL_N) % TRAIL_N;
        uint16_t c;
        if (i < trail_count / 3) c = COL_AMBER_DIM;
        else if (i < 2 * trail_count / 3) c = COL_AMBER_MID;
        else c = COL_AMBER;
        gfx_pixel(trail[idx][0], trail[idx][1], c);
    }
}

static void draw_symstream(void)
{
    gfx_rect(SYM_X - 1, SYM_Y - 1, SYM_W + 2, SYM_H + 2, COL_PLATE);
    gfx_line(SYM_X - 1, SYM_Y - 1, SYM_X + SYM_W, SYM_Y - 1, COL_SIG);
    gfx_text(SYM_X + 2, SYM_Y + 3, "TRI", COL_MUTED, 1);

    const int cols = 12, cell = 8, gap = 1;
    int x0 = SYM_X + 4, y0 = SYM_Y + 14;
    for (int i = 0; i < SYM_N; i++) {
        int idx = (sym_head - SYM_N + i + 2 * SYM_N) % SYM_N;
        uint16_t c = tri_color(syms[idx]);
        gfx_fill_rect(x0 + (i % cols) * (cell + gap), y0 + (i / cols) * (cell + gap), cell, cell, c);
    }
}

static void draw_status(const lz_state_f_t *s, int tri, uint32_t uptime_s)
{
    char line[32];
    gfx_line(0, DATA_Y - 1, LCD_W - 1, DATA_Y - 1, COL_PLATE);

    snprintf(line, sizeof(line), "X%+.1f Y%+.1f Z%+.1f", (double)s->x, (double)s->y, (double)s->z);
    gfx_text(2, DATA_Y, line, COL_TEXT, 1);

    double h = 0.0;
    if (tri_total > 0) {
        for (int k = 0; k < 3; k++) {
            if (tri_cnt[k] > 0) {
                double p = (double)tri_cnt[k] / (double)tri_total;
                h -= p * (log(p) / log(2.0));
            }
        }
    }
    snprintf(line, sizeof(line), "SYM=%c  H1=%.3f", "LCR"[tri], h);
    gfx_text(2, DATA_Y + 9, line, tri_color(tri), 1);

    int p0 = tri_total ? (int)(100.0 * tri_cnt[0] / tri_total) : 0;
    int p1 = tri_total ? (int)(100.0 * tri_cnt[1] / tri_total) : 0;
    int p2 = tri_total ? (int)(100.0 * tri_cnt[2] / tri_total) : 0;
    snprintf(line, sizeof(line), "L%02d C%02d R%02d", p0, p1, p2);
    gfx_text(2, DATA_Y + 18, line, COL_MUTED, 1);

    char foot[32];
    snprintf(foot, sizeof(foot), "UP %lu:%02lu", (unsigned long)(uptime_s / 60), (unsigned long)(uptime_s % 60));
    gfx_text(2, LCD_H - 10, foot, COL_MUTED, 1);
    snprintf(foot, sizeof(foot), "FPS %lu", (unsigned long)fps);
    gfx_text(LCD_W - gfx_text_w(foot, 1) - 2, LCD_H - 10, foot, COL_MUTED, 1);
}

void hud_run(void)
{
    lz_state_f_t lz;
    lz_init_f(&lz, 1.0f, 1.0f, 1.0f);

    trail_head = trail_count = 0;
    sym_head = 0;
    for (int i = 0; i < SYM_N; i++) syms[i] = 1;
    tri_cnt[0] = tri_cnt[1] = tri_cnt[2] = 0;
    tri_total = 0;

    int64_t start_us = esp_timer_get_time();
    int64_t last_fps_us = start_us;
    uint32_t frames = 0;

    while (1) {
        int tri = 1;
        for (int i = 0; i < STEPS_PER_FRAME; i++) {
            lz_step_f(&lz, 0.005f);
            tri = tri_classify((double)lz.x, 1.0);
            tri_cnt[tri]++;
            tri_total++;
        }

        int px = PLOT_X + (int)((lz.x + 25.0f) / 50.0f * (PLOT_W - 1));
        int py = PLOT_Y + (int)((lz.y + 35.0f) / 70.0f * (PLOT_H - 1));
        trail_push(px, py);

        syms[sym_head] = (uint8_t)tri;
        sym_head = (sym_head + 1) % SYM_N;

        int64_t now = esp_timer_get_time();
        uint32_t uptime_s = (uint32_t)((now - start_us) / 1000000);

        gfx_fill(COL_BG);

        gfx_text(2, 1, "TRIMATRIX", COL_TEXT, 2);
        gfx_fill_rect(LCD_W - 16, 4, 8, 8, COL_SIG);
        gfx_text(LCD_W - 46, 1, "RUN", COL_MUTED, 1);
        gfx_line(0, TITLE_H, LCD_W - 1, TITLE_H, COL_PLATE);

        draw_plot();
        draw_symstream();
        draw_status(&lz, tri, uptime_s);

        lcd_flush();

        frames++;
        if (now - last_fps_us >= 1000000) {
            fps = frames;
            frames = 0;
            last_fps_us = now;
        }

        vTaskDelay(pdMS_TO_TICKS(30));
    }
}
