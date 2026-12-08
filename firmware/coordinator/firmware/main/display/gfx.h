#pragma once

#include <stdint.h>

/* 科技前卫配色（取自 multiagent HUD 的 theme.css）。 */
#define RGB565(r, g, b) ((((r) >> 3) << 11) | (((g) >> 2) << 5) | ((b) >> 3))

#define COL_BG      RGB565(0x07, 0x09, 0x0B)   /* 近黑石墨背景 */
#define COL_PLATE   RGB565(0x0C, 0x0E, 0x11)   /* 石墨面板 */
#define COL_TEXT    RGB565(0xE8, 0xE6, 0xDF)   /* 暖白文字 */
#define COL_MUTED   RGB565(0x9A, 0x9C, 0x9B)   /* 灰 */
#define COL_SIG     RGB565(0xF2, 0xE1, 0x4C)   /* 信号黄（唯一"活/选中"） */
#define COL_AMBER   RGB565(0xFF, 0xB4, 0x69)   /* 琥珀 */
#define COL_CYAN    RGB565(0x7C, 0xC6, 0xFF)   /* 青 */

/* 三进制符号色：L=青, C=白, R=琥珀（对应三元 L/C/R）。 */
#define COL_TRI_L   COL_CYAN
#define COL_TRI_C   COL_TEXT
#define COL_TRI_R   COL_AMBER

void gfx_init(uint16_t *fb, int w, int h);

void gfx_fill(uint16_t color);

void gfx_pixel(int x, int y, uint16_t color);

/* Bresenham 线段。 */
void gfx_line(int x0, int y0, int x1, int y1, uint16_t color);

/* 空心矩形 (x,y)-(x+w-1,y+h-1)。 */
void gfx_rect(int x, int y, int w, int h, uint16_t color);

/* 填充矩形。 */
void gfx_fill_rect(int x, int y, int w, int h, uint16_t color);

/* 空心圆。 */
void gfx_circle(int cx, int cy, int r, uint16_t color);

/* 5x7 ASCII 字体，scale 放大（1/2/3...）。 */
void gfx_text(int x, int y, const char *s, uint16_t color, int scale);

/* 文本像素宽度 = 6*scale*len。 */
int gfx_text_w(const char *s, int scale);
