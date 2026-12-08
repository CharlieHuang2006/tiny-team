#ifndef OLED_H
#define OLED_H

#include <stdbool.h>
#include <stdint.h>

#define OLED_W      128
#define OLED_HEIGHT 64
#define OLED_COLS   21   /* 128 / 6 px per glyph */
#define OLED_ROWS   8    /* 64 / 8 px pages     */

/* Bring up the I2C bus and probe for an SSD1306 at 0x3C or 0x3D.
 * Returns 0 on success, -1 if nothing answered (the caller should then just
 * keep printing to UART -- the board may have no panel at all). */
int  oled_init(int scl_gpio, int sda_gpio);
bool oled_present(void);

void oled_clear(void);
void oled_text(int row, int col, const char *s);
void oled_printf(int row, const char *fmt, ...);
void oled_flush(void);

#endif
