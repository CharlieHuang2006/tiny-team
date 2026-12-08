#include "gfx.h"
#include <string.h>

/* 5x7 ASCII 字体表（0x20..0x7F），定义在 font5x7.h。 */
#include "font5x7.h"

static uint16_t *s_fb;
static int s_w, s_h;

void gfx_init(uint16_t *fb, int w, int h)
{
    s_fb = fb;
    s_w = w;
    s_h = h;
}

void gfx_fill(uint16_t color)
{
    for (int i = 0; i < s_w * s_h; i++) {
        s_fb[i] = color;
    }
}

void gfx_pixel(int x, int y, uint16_t color)
{
    if (x < 0 || x >= s_w || y < 0 || y >= s_h) {
        return;
    }
    s_fb[y * s_w + x] = color;
}

void gfx_line(int x0, int y0, int x1, int y1, uint16_t color)
{
    int dx = (x1 > x0) ? (x1 - x0) : (x0 - x1);
    int dy = (y1 > y0) ? (y0 - y1) : (y1 - y0);
    int sx = (x0 < x1) ? 1 : -1;
    int sy = (y0 < y1) ? 1 : -1;
    int err = dx + dy;

    while (1) {
        gfx_pixel(x0, y0, color);
        if (x0 == x1 && y0 == y1) {
            break;
        }
        int e2 = 2 * err;
        if (e2 >= dy) {
            err += dy;
            x0 += sx;
        }
        if (e2 <= dx) {
            err += dx;
            y0 += sy;
        }
    }
}

void gfx_rect(int x, int y, int w, int h, uint16_t color)
{
    gfx_line(x, y, x + w - 1, y, color);
    gfx_line(x, y + h - 1, x + w - 1, y + h - 1, color);
    gfx_line(x, y, x, y + h - 1, color);
    gfx_line(x + w - 1, y, x + w - 1, y + h - 1, color);
}

void gfx_fill_rect(int x, int y, int w, int h, uint16_t color)
{
    for (int yy = y; yy < y + h; yy++) {
        for (int xx = x; xx < x + w; xx++) {
            gfx_pixel(xx, yy, color);
        }
    }
}

void gfx_circle(int cx, int cy, int r, uint16_t color)
{
    int x = r, y = 0;
    int err = 1 - r;
    while (x >= y) {
        gfx_pixel(cx + x, cy + y, color);
        gfx_pixel(cx - x, cy + y, color);
        gfx_pixel(cx + x, cy - y, color);
        gfx_pixel(cx - x, cy - y, color);
        gfx_pixel(cx + y, cy + x, color);
        gfx_pixel(cx - y, cy + x, color);
        gfx_pixel(cx + y, cy - x, color);
        gfx_pixel(cx - y, cy - x, color);
        y++;
        if (err < 0) {
            err += 2 * y + 1;
        } else {
            x--;
            err += 2 * (y - x) + 1;
        }
    }
}

void gfx_text(int x, int y, const char *s, uint16_t color, int scale)
{
    if (scale < 1) {
        scale = 1;
    }
    int cursor = x;
    for (; *s; s++) {
        unsigned c = (unsigned char)*s;
        if (c < 0x20 || c > 0x7F) {
            c = '?';
        }
        const uint8_t *g = font5x7[c - 0x20];
        for (int col = 0; col < 5; col++) {
            for (int row = 0; row < 7; row++) {
                if (g[col] & (1u << row)) {
                    gfx_fill_rect(cursor + col * scale, y + row * scale, scale, scale, color);
                }
            }
        }
        cursor += 6 * scale;
    }
}

int gfx_text_w(const char *s, int scale)
{
    return (int)strlen(s) * 6 * scale;
}
