#include "cosmos.h"

#include "lcd.h"
#include "gfx.h"
#include "mic.h"
#include "speaker.h"
#include "wave_drive.h"
#include "tinyml.h"
#include "separation.h"
#include "json_ai.h"
#include "core/chaos.h"
#include "core/ternary.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "esp_random.h"
#include <math.h>

/* 多彩抽象色表（科技风） */
#define COL_VIOLET   RGB565(0xB7, 0x8B, 0xFF)
#define COL_MAGENTA  RGB565(0xFF, 0x6E, 0xC7)
#define COL_DEEPBLUE RGB565(0x1A, 0x2A, 0x4A)
#define COL_INDIGO   RGB565(0x35, 0x3A, 0x7A)
#define COL_TEAL     RGB565(0x3E, 0xD6, 0xC9)
#define COL_ROSE     RGB565(0xFF, 0x8F, 0xB0)
#define COL_GREEN    RGB565(0x6E, 0xFF, 0x9E)
#define COL_GOLD     RGB565(0xFF, 0xD7, 0x5E)

static const uint16_t palette[8] = {
    COL_CYAN, COL_TEAL, COL_VIOLET, COL_MAGENTA,
    COL_ROSE, COL_AMBER, COL_GOLD, COL_SIG,
};

#define TRAIL    480
#define STARS    60
#define GALAXY   120
#define NEURONS  16
#define FLOW     50
#define PULSES   20

typedef struct { float x, y; uint8_t ph; } star_t;
typedef struct { float ang, r, angspd; uint8_t shade; } gpart_t;
typedef struct { float x, y, vx, vy; uint8_t kind; uint8_t ph; } neuron_t;
typedef struct { float x, y, ph; } flow_t;
typedef struct { int a, b; float pos, spd; } pulse_t;

static star_t    stars[STARS];
static gpart_t   gals[GALAXY];
static neuron_t  neurons[NEURONS];
static flow_t    flows[FLOW];
static pulse_t   pulses[PULSES];
static int       links[NEURONS][3];
static float     links_curve[NEURONS][3];   /* 每条树突的弯曲偏移 */

static int16_t   trailx[TRAIL], traily[TRAIL];
static int       trail_head, trail_count;

static wave_lorenz_t wl;
static int          tri_cur = 1;
static uint32_t     tri_cnt[3];
static uint32_t     tri_total;
static double       h1 = 0.0;

#define TRISYM_N 32
static uint8_t  trisym[TRISYM_N];   /* 声波驱动的三进制符号历史 */
static int      trisym_head;
static long long bal_int = 0;       /* 平衡三进制整数（运算结果） */

static bool     recording = true;   /* 记录一分钟 */
static int      rec_second = 0;
static int64_t  rec_start_us = 0;

#define H1_HIST 60
static float h1_hist[H1_HIST];      /* H1 熵率历史（趋势条用） */
static int   h1_hist_head;

static tinyml_t ml;                  /* 最最微型 TinyML（感知器） */
static float ml_y = 0.5f;           /* 推理输出 [0,1] */
static int   ml_steps = 0;          /* 训练步数 */

static separation_t  sep;           /* 声/音分离结果 */
static json_ai_result_t ai;         /* JSON AI 决策结果 */
static char ai_json[128];           /* 序列化 JSON */

static float frand(void) { return (float)(esp_random() % 10000) / 10000.0f; }
static float frand_r(float lo, float hi) { return lo + frand() * (hi - lo); }

static void cosmos_init(void)
{
    for (int i = 0; i < STARS; i++) {
        stars[i].x = frand_r(0, LCD_W);
        stars[i].y = frand_r(0, LCD_H);
        stars[i].ph = (uint8_t)(esp_random() % 256);
    }
    for (int i = 0; i < GALAXY; i++) {
        gals[i].r = frand_r(2, 58);
        gals[i].ang = gals[i].r * 0.35f + frand_r(-0.5f, 0.5f);
        gals[i].angspd = 0.09f / (0.4f + gals[i].r * 0.03f);
        gals[i].shade = (uint8_t)(255 - (int)(gals[i].r * 3.5f));
    }
    for (int i = 0; i < NEURONS; i++) {
        neurons[i].x = frand_r(4, LCD_W - 4);
        neurons[i].y = frand_r(4, LCD_H - 4);
        neurons[i].vx = frand_r(-0.4f, 0.4f);
        neurons[i].vy = frand_r(-0.4f, 0.4f);
        neurons[i].kind = (uint8_t)(i % 3);
        neurons[i].ph = (uint8_t)(esp_random() % 256);
        links[i][0] = (i + 1) % NEURONS;
        links[i][1] = (i + 3) % NEURONS;
        links[i][2] = (i + 7) % NEURONS;
        links_curve[i][0] = frand_r(-0.6f, 0.6f);
        links_curve[i][1] = frand_r(-0.6f, 0.6f);
        links_curve[i][2] = frand_r(-0.6f, 0.6f);
    }
    for (int i = 0; i < PULSES; i++) {
        pulses[i].a = (int)(esp_random() % NEURONS);
        pulses[i].b = (int)(esp_random() % NEURONS);
        pulses[i].pos = frand();
        pulses[i].spd = frand_r(0.02f, 0.08f);
    }
    for (int i = 0; i < FLOW; i++) {
        flows[i].x = frand_r(0, LCD_W);
        flows[i].y = frand_r(0, LCD_H);
        flows[i].ph = frand_r(0, 6.283f);
    }
    wave_lorenz_init(&wl, 100.0f);
}

static void draw_stars(float t)
{
    for (int i = 0; i < STARS; i++) {
        float tw = 0.5f + 0.5f * sinf(t * 2.0f + stars[i].ph * 0.05f);
        if (tw > 0.42f) {
            uint16_t c = COL_MUTED;
            if (tw > 0.75f) c = COL_TEXT;
            if (tw > 0.92f) c = COL_SIG;
            gfx_pixel((int)stars[i].x, (int)stars[i].y, c);
        }
    }
}

static void draw_galaxy(float t, float lz_z)
{
    float cx = 175, cy = 58;
    float spin = 0.7f + 0.3f * fabsf(lz_z) / 50.0f;   /* Lorenz z 驱动转速 */
    for (int i = 0; i < GALAXY; i++) {
        gals[i].ang += gals[i].angspd * spin;
        float x = cx + gals[i].r * cosf(gals[i].ang);
        float y = cy + gals[i].r * 0.55f * sinf(gals[i].ang);
        uint16_t c;
        int sh = gals[i].shade;
        if (sh > 200) c = COL_TEXT;
        else if (sh > 150) c = COL_SIG;
        else if (sh > 90) c = palette[(int)(t * 2) & 7];
        else if (sh > 40) c = COL_VIOLET;
        else c = COL_DEEPBLUE;
        gfx_pixel((int)x, (int)y, c);
        if (gals[i].r < 10) {
            gfx_fill_rect((int)x - 1, (int)y - 1, 3, 3, c);
        }
    }
    gfx_fill_rect((int)cx - 3, (int)cy - 2, 7, 5, COL_TEXT);
    gfx_fill_rect((int)cx - 1, (int)cy - 3, 3, 7, COL_TEXT);
}


static uint16_t tri_color(int t)
{
    if (t == 0) return COL_CYAN;    /* L */
    if (t == 2) return COL_AMBER;   /* R */
    return COL_TEXT;                 /* C */
}

/* 平衡三进制编码：L=-1, C=0, R=+1，高位在前。 */
static long long balanced_encode(const uint8_t *syms, int n)
{
    long long v = 0;
    for (int i = 0; i < n; i++) {
        int d = (syms[i] == 0) ? -1 : (syms[i] == 2 ? 1 : 0);
        v = v * 3 + d;
    }
    return v;
}

static void trail_push(int px, int py)
{
    trailx[trail_head] = (int16_t)px;
    traily[trail_head] = (int16_t)py;
    trail_head = (trail_head + 1) % TRAIL;
    if (trail_count < TRAIL) trail_count++;
}

/* 弯曲树突：二次贝塞尔，控制点垂直于连线方向偏移，模仿神经细胞。 */
static void draw_dendrite(int x0, int y0, int x1, int y1, float curve, uint16_t color)
{
    float dx = (float)(x1 - x0);
    float dy = (float)(y1 - y0);
    float len = sqrtf(dx * dx + dy * dy);
    if (len < 2.0f) {
        gfx_pixel(x0, y0, color);
        return;
    }
    float nx = -dy / len;                 /* 垂直单位向量 */
    float ny = dx / len;
    float bend = len * 0.4f * curve;
    float cx = (x0 + x1) * 0.5f + nx * bend;
    float cy = (y0 + y1) * 0.5f + ny * bend;

    int steps = (int)(len / 1.5f) + 2;
    for (int s = 0; s <= steps; s++) {
        float t = (float)s / steps;
        float mt = 1.0f - t;
        float px = mt * mt * x0 + 2.0f * mt * t * cx + t * t * x1;
        float py = mt * mt * y0 + 2.0f * mt * t * cy + t * t * y1;
        gfx_pixel((int)px, (int)py, color);
    }
}

/* Lorenz 吸引子轨迹：核心视觉，实时反映计算进程，多彩渐变。 */
static void draw_trail(void)
{
    for (int i = 0; i < trail_count; i++) {
        int idx = (trail_head - trail_count + i + TRAIL) % TRAIL;
        uint16_t c;
        if (i < trail_count / 2) {
            c = COL_DEEPBLUE;               /* 旧轨迹淡出 */
        } else {
            c = palette[(i * 3) & 7];       /* 新轨迹多彩 */
        }
        gfx_pixel(trailx[idx], traily[idx], c);
    }
}

static uint16_t neuron_color(int kind, float flash)
{
    uint16_t base;
    if (kind == 0) base = COL_CYAN;
    else if (kind == 1) base = COL_AMBER;
    else base = COL_TEXT;
    if (flash > 0.85f) return COL_SIG;      /* 脉冲高亮 */
    if (flash > 0.55f) return base;
    return COL_DEEPBLUE;                     /* 暗态 */
}

static void draw_neurons(float t, int tri)
{
    /* 1. 无规则游走 + 边界反弹 */
    for (int i = 0; i < NEURONS; i++) {
        neurons[i].x += neurons[i].vx;
        neurons[i].y += neurons[i].vy;
        if (neurons[i].x < 3 || neurons[i].x > LCD_W - 3) neurons[i].vx = -neurons[i].vx;
        if (neurons[i].y < 3 || neurons[i].y > LCD_H - 3) neurons[i].vy = -neurons[i].vy;
        neurons[i].x = fminf(fmaxf(neurons[i].x, 3), LCD_W - 3);
        neurons[i].y = fminf(fmaxf(neurons[i].y, 3), LCD_H - 3);
    }

    /* 2. 树突连接（弯曲延伸） */
    for (int i = 0; i < NEURONS; i++) {
        for (int k = 0; k < 3; k++) {
            int j = links[i][k];
            draw_dendrite((int)neurons[i].x, (int)neurons[i].y,
                          (int)neurons[j].x, (int)neurons[j].y,
                          links_curve[i][k], COL_DEEPBLUE);
        }
    }

    /* 3. 脉冲沿连接传播（颜色 = 当前三进制符号色） */
    uint16_t pc = tri_color(tri);
    for (int i = 0; i < PULSES; i++) {
        pulses[i].pos += pulses[i].spd;
        if (pulses[i].pos > 1.0f) {
            pulses[i].pos = 0;
            pulses[i].a = (int)(esp_random() % NEURONS);
            pulses[i].b = (int)(esp_random() % NEURONS);
        }
        int a = pulses[i].a, b = pulses[i].b;
        float px = neurons[a].x + (neurons[b].x - neurons[a].x) * pulses[i].pos;
        float py = neurons[a].y + (neurons[b].y - neurons[a].y) * pulses[i].pos;
        gfx_fill_rect((int)px - 1, (int)py - 1, 3, 3, pc);
    }

    /* 4. 神经元胞体：变色闪烁（受三进制符号影响） */
    for (int i = 0; i < NEURONS; i++) {
        float flash = 0.5f + 0.5f * sinf(t * 3.0f + neurons[i].ph * 0.08f);
        uint16_t c = neuron_color(neurons[i].kind, flash);
        if (neurons[i].kind == (uint8_t)(tri)) {
            c = COL_SIG;                     /* 与当前符号同类的神经元点亮 */
        }
        gfx_circle((int)neurons[i].x, (int)neurons[i].y, 3, c);
        gfx_fill_rect((int)neurons[i].x - 1, (int)neurons[i].y - 1, 3, 3, c);
    }
}

static void draw_flow(float t, float lz_x, float lz_y)
{
    float gx = lz_x * 0.06f;      /* Lorenz x/y 驱动流场 */
    float gy = lz_y * 0.06f;
    for (int i = 0; i < FLOW; i++) {
        float x = flows[i].x, y = flows[i].y;
        float vx = sinf(y * 0.06f + t * 0.6f + gx) * 0.9f;
        float vy = cosf(x * 0.06f + t * 0.45f + gy) * 0.9f;
        flows[i].x += vx;
        flows[i].y += vy;
        if (flows[i].x < 0) flows[i].x += LCD_W;
        if (flows[i].x >= LCD_W) flows[i].x -= LCD_W;
        if (flows[i].y < 0) flows[i].y += LCD_H;
        if (flows[i].y >= LCD_H) flows[i].y -= LCD_H;

        uint16_t c = palette[(i + (int)(t * 4)) & 7];
        gfx_pixel((int)flows[i].x, (int)flows[i].y, c);
        gfx_pixel((int)(flows[i].x - vx * 3), (int)(flows[i].y - vy * 3), COL_DEEPBLUE);
    }
}

/* 声/音分离 + JSON AI 决策显示 */
static void draw_ai(void)
{
    char buf[48];
    /* 声/音分离占比 + AI 决策（黄色） */
    snprintf(buf, sizeof(buf), "T%dN%d %s:%s", (int)(sep.tone * 100.0f),
             (int)(sep.noise * 100.0f), ai.class_, ai.decision);
    gfx_text(LCD_W - gfx_text_w(buf, 1) - 2, 62, buf, COL_GOLD, 1);
}

/* 醒目的 H1 熵率读数 + 声/音分类 + 趋势条 */
static void draw_h1(void)
{
    /* 大号 H1 读数（右上角，天绿色） */
    char buf[32];
    snprintf(buf, sizeof(buf), "H1 %.2f", h1);
    gfx_text(LCD_W - gfx_text_w(buf, 3) - 2, 16, buf, COL_TEAL, 3);

    /* 声/音分类：H1 高=声(杂波)，H1 低=音(单波) */
    const char *cls;
    uint16_t cc;
    if (h1 > 1.30f) { cls = "NOISE"; cc = COL_AMBER; }
    else if (h1 < 0.90f) { cls = "TONE"; cc = COL_CYAN; }
    else { cls = "MIX"; cc = COL_MUTED; }
    gfx_text(LCD_W - gfx_text_w(cls, 1) - 2, 42, cls, cc, 1);

    /* TinyML 感知器分类 + 置信度 */
    {
        char mbuf[32];
        const char *mlcls = (ml_y > 0.5f) ? "ML:TONE" : "ML:NOISE";
        float conf = (ml_y > 0.5f) ? ml_y : (1.0f - ml_y);
        snprintf(mbuf, sizeof(mbuf), "%s %.0f%%", mlcls, conf * 100.0f);
        gfx_text(LCD_W - gfx_text_w(mbuf, 1) - 2, 52, mbuf, (ml_y > 0.5f) ? COL_CYAN : COL_AMBER, 1);
    }

    /* H1 趋势条（最近 60 个值，0~1.6 映射到 0~12 像素） */
    for (int i = 0; i < H1_HIST; i++) {
        int idx = (h1_hist_head - H1_HIST + i + 2 * H1_HIST) % H1_HIST;
        int h = (int)(h1_hist[idx] / 1.6f * 12.0f);
        if (h < 1) h = 1;
        if (h > 12) h = 12;
        gfx_fill_rect(LCD_W - H1_HIST * 3 - 2 + i * 3, 78 - h, 2, h, cc);
    }
}

/* 运算显现：声波驱动的三进制符号流 + 平衡三进制整数 + 熵率 */
static void draw_compute(void)
{
    /* 符号流（32 个，L=青 C=白 R=琥珀） */
    for (int i = 0; i < TRISYM_N; i++) {
        int idx = (trisym_head - TRISYM_N + i + 2 * TRISYM_N) % TRISYM_N;
        gfx_fill_rect(2 + i * 6, 84, 5, 5, tri_color(trisym[idx]));
    }
    /* 平衡三进制整数 + 熵率 + 记录状态 */
    char buf[64];
    snprintf(buf, sizeof(buf), "BAL=%lld  H1=%.2f", bal_int, h1);
    gfx_text(2, 92, buf, COL_TEXT, 1);

    char rbuf[16];
    if (recording) {
        snprintf(rbuf, sizeof(rbuf), "REC %d/60", rec_second);
    } else {
        snprintf(rbuf, sizeof(rbuf), "REC DONE");
    }
    gfx_text(LCD_W - gfx_text_w(rbuf, 1) - 2, 92, rbuf, COL_SIG, 1);
}

/* 声波自然流实时映射：底部波形 + 三进制切片颜色 + 混沌声音频率。 */
static void draw_wave(void)
{
    int n = mic_wave_count();
    const int wy0 = 100, wy1 = 130;
    gfx_line(0, wy0 - 2, LCD_W - 1, wy0 - 2, COL_PLATE);

    /* 标题 + 混沌声音频率（当前 Lorenz x 调制） */
    gfx_text(2, wy0 - 1, "SOUND", COL_MUTED, 1);
    float freq = 300.0f + (wl.s.x + 25.0f) * 40.0f;
    char buf[24];
    snprintf(buf, sizeof(buf), "CH %dHz", (int)freq);
    gfx_text(LCD_W - gfx_text_w(buf, 1) - 2, wy0 - 1, buf, COL_SIG, 1);

    /* 波形 + 三进制切片颜色（L=青 C=白 R=琥珀） */
    for (int i = 0; i < n && i < LCD_W; i++) {
        int16_t v = mic_wave_val(i);
        int mid = (wy0 + wy1) / 2;
        int y = mid - (int)((float)v * (wy1 - wy0) / 2 / 32768.0f);
        if (y < wy0 + 3) y = wy0 + 3;
        if (y > wy1) y = wy1;
        uint16_t c = tri_color((int)mic_wave_tri(i));
        gfx_pixel(i, y, c);
    }
}

void cosmos_run(void)
{
    cosmos_init();
    mic_init();               /* 声波三进制切片（麦克风未接也能运行） */
    tinyml_init(&ml);
    int64_t start = esp_timer_get_time();
    rec_start_us = start;
    rec_second = 0;
    recording = true;

    while (1) {
        /* 声波采样 —— 介质动力学进入计算 */
        mic_sample();
        wl.wave = (float)mic_wave_last() / 32768.0f;   /* 归一化 [-1,1] */

        /* 声/音分离：Goertzel 主频集中度 */
        separation_process(mic_frame_data(), mic_frame_len(), &sep);

        /* 声波驱动的 Lorenz 步（声波改变动力学，不是旁观者） */
        for (int i = 0; i < 8; i++) {
            wave_lorenz_step(&wl, 0.005f);
            tri_cur = tri_classify((double)wl.s.x, 1.0);
            tri_cnt[tri_cur]++;
            tri_total++;
            trisym[trisym_head] = (uint8_t)tri_cur;
            trisym_head = (trisym_head + 1) % TRISYM_N;
            int px = (int)((wl.s.x + 25.0f) / 50.0f * (LCD_W - 1));
            int py = (int)((wl.s.y + 35.0f) / 70.0f * (LCD_H - 1));
            trail_push(px, py);
        }

        /* 混沌具像化：扬声器播出混沌声音（自放自听），麦克风再采回切片 */
        speaker_set_chaos(wl.s.x, wl.s.y, wl.s.z);

        /* 运算：最近 32 个声波驱动符号 → 平衡三进制整数 */
        bal_int = 0;
        for (int i = 0; i < TRISYM_N; i++) {
            int idx = (trisym_head - TRISYM_N + i + 2 * TRISYM_N) % TRISYM_N;
            int d = (trisym[idx] == 0) ? -1 : (trisym[idx] == 2 ? 1 : 0);
            bal_int = bal_int * 3 + d;
        }

        h1 = 0.0;
        if (tri_total > 0) {
            for (int k = 0; k < 3; k++) {
                if (tri_cnt[k] > 0) {
                    double p = (double)tri_cnt[k] / (double)tri_total;
                    h1 -= p * (log(p) / log(2.0));
                }
            }
        }

        /* H1 历史趋势 */
        h1_hist[h1_hist_head] = (float)h1;
        h1_hist_head = (h1_hist_head + 1) % H1_HIST;

        /* JSON AI：声/音分离 + 自然算力（Lorenz 状态）→ 决策（多分类） */
        json_ai_decide2(sep.tone, sep.noise, sep.total_energy, (float)h1, wl.s.x, &ai);
        json_ai_to_json(&ai, ai_json, sizeof(ai_json));

        /* TinyML：特征（最近 32 符号 L/C/R 占比）+ 弱标签（H1）+ 在线训练 */
        {
            float feat[3] = {0, 0, 0};
            for (int i = 0; i < TRISYM_N; i++) {
                int idx = (trisym_head - TRISYM_N + i + 2 * TRISYM_N) % TRISYM_N;
                feat[trisym[idx]] += 1.0f / (float)TRISYM_N;
            }
            float target = (h1 < 1.10f) ? 1.0f : 0.0f;   /* H1 低=音(1)，H1 高=声(0) */
            tinyml_train(&ml, feat, target, 0.05f);
            ml_y = tinyml_forward(&ml, feat);
            ml_steps++;
        }

        /* 记录：每秒一行，60 秒后 REC DONE */
        if (recording) {
            int sec = (int)((esp_timer_get_time() - rec_start_us) / 1000000);
            if (sec > rec_second) {
                rec_second = sec;
                printf("REC t=%ds wave=%+.3f bal=%lld h1=%.3f L=%lu C=%lu R=%lu\n",
                       sec, (double)wl.wave, bal_int, h1,
                       (unsigned long)tri_cnt[0], (unsigned long)tri_cnt[1], (unsigned long)tri_cnt[2]);
                if (sec >= 60) {
                    recording = false;
                    printf("REC DONE\n");
                }
            }
        }

        float t = (float)((esp_timer_get_time() - start) / 1000000.0);

        gfx_fill(COL_BG);
        draw_stars(t);
        draw_galaxy(t, wl.s.z);
        draw_trail();
        draw_neurons(t, tri_cur);
        draw_flow(t, wl.s.x, wl.s.y);
        draw_h1();
        draw_ai();
        draw_compute();
        draw_wave();
        lcd_flush();

        vTaskDelay(pdMS_TO_TICKS(33));   /* ~30 fps */
    }
}
