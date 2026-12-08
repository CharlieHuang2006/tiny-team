/*
 * Minimal SSD1306 (128x64) driver over I2C, plus a 5x7 ASCII font.
 *
 * Deliberately tiny: no LVGL, no graphics library, one 1 KB framebuffer and a
 * six-line text grid.  That is all the parameter display needs, and it keeps
 * the render cost at ~25 ms once per second (1024 bytes at 400 kHz).
 */
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/i2c_master.h"

#include "oled.h"

static const char *TAG = "oled";

#define OLED_ADDR_1 0x3C
#define OLED_ADDR_2 0x3D
#define I2C_TIMEOUT_MS 8
/* Note: the actual clock is chosen at runtime by try_speed() -- these modules
 * vary wildly, one of the two boards drops every transfer at 400 kHz while
 * the other is clean there. */

/* A dead panel must not stall the caller: if the SDA line is held low by an
 * unpowered module, every transfer burns a full timeout.  So a frame may fail
 * twice, then the driver declares the panel offline and stops touching the
 * bus, retrying once every RETRY_US instead. */
#define MAX_BAD_FRAMES 2
#define RETRY_US       (5 * 1000 * 1000)

static i2c_master_bus_handle_t  s_bus;
static i2c_master_dev_handle_t  s_dev;
static bool                     s_present;
static bool                     s_offline;
static int                      s_consec_fail;
static int64_t                  s_next_retry_us;
static int                      s_scl_gpio = -1;
static int                      s_sda_gpio = -1;
static uint8_t                  s_fb[OLED_HEIGHT / 8][OLED_W];

/* 5x7 glyphs for ASCII 0x20..0x7F, five column bytes each, LSB = top row. */
static const uint8_t s_font[96][5] = {
    {0x00, 0x00, 0x00, 0x00, 0x00}, /*   */
    {0x00, 0x00, 0x5F, 0x00, 0x00}, /* ! */
    {0x00, 0x07, 0x00, 0x07, 0x00}, /* " */
    {0x14, 0x7F, 0x14, 0x7F, 0x14}, /* # */
    {0x24, 0x2A, 0x7F, 0x2A, 0x12}, /* $ */
    {0x23, 0x13, 0x08, 0x64, 0x62}, /* % */
    {0x36, 0x49, 0x55, 0x22, 0x50}, /* & */
    {0x00, 0x05, 0x03, 0x00, 0x00}, /* ' */
    {0x00, 0x1C, 0x22, 0x41, 0x00}, /* ( */
    {0x00, 0x41, 0x22, 0x1C, 0x00}, /* ) */
    {0x14, 0x08, 0x3E, 0x08, 0x14}, /* * */
    {0x08, 0x08, 0x3E, 0x08, 0x08}, /* + */
    {0x00, 0x50, 0x30, 0x00, 0x00}, /* , */
    {0x08, 0x08, 0x08, 0x08, 0x08}, /* - */
    {0x00, 0x60, 0x60, 0x00, 0x00}, /* . */
    {0x20, 0x10, 0x08, 0x04, 0x02}, /* / */
    {0x3E, 0x51, 0x49, 0x45, 0x3E}, /* 0 */
    {0x00, 0x42, 0x7F, 0x40, 0x00}, /* 1 */
    {0x42, 0x61, 0x51, 0x49, 0x46}, /* 2 */
    {0x21, 0x41, 0x45, 0x4B, 0x31}, /* 3 */
    {0x18, 0x14, 0x12, 0x7F, 0x10}, /* 4 */
    {0x27, 0x45, 0x45, 0x45, 0x39}, /* 5 */
    {0x3C, 0x4A, 0x49, 0x49, 0x30}, /* 6 */
    {0x01, 0x71, 0x09, 0x05, 0x03}, /* 7 */
    {0x36, 0x49, 0x49, 0x49, 0x36}, /* 8 */
    {0x06, 0x49, 0x49, 0x29, 0x1E}, /* 9 */
    {0x00, 0x36, 0x36, 0x00, 0x00}, /* : */
    {0x00, 0x56, 0x36, 0x00, 0x00}, /* ; */
    {0x08, 0x14, 0x22, 0x41, 0x00}, /* < */
    {0x14, 0x14, 0x14, 0x14, 0x14}, /* = */
    {0x00, 0x41, 0x22, 0x14, 0x08}, /* > */
    {0x02, 0x01, 0x51, 0x09, 0x06}, /* ? */
    {0x32, 0x49, 0x79, 0x41, 0x3E}, /* @ */
    {0x7E, 0x11, 0x11, 0x11, 0x7E}, /* A */
    {0x7F, 0x49, 0x49, 0x49, 0x36}, /* B */
    {0x3E, 0x41, 0x41, 0x41, 0x22}, /* C */
    {0x7F, 0x41, 0x41, 0x22, 0x1C}, /* D */
    {0x7F, 0x49, 0x49, 0x49, 0x41}, /* E */
    {0x7F, 0x09, 0x09, 0x09, 0x01}, /* F */
    {0x3E, 0x41, 0x49, 0x49, 0x7A}, /* G */
    {0x7F, 0x08, 0x08, 0x08, 0x7F}, /* H */
    {0x00, 0x41, 0x7F, 0x41, 0x00}, /* I */
    {0x20, 0x40, 0x41, 0x3F, 0x01}, /* J */
    {0x7F, 0x08, 0x14, 0x22, 0x41}, /* K */
    {0x7F, 0x40, 0x40, 0x40, 0x40}, /* L */
    {0x7F, 0x02, 0x0C, 0x02, 0x7F}, /* M */
    {0x7F, 0x04, 0x08, 0x10, 0x7F}, /* N */
    {0x3E, 0x41, 0x41, 0x41, 0x3E}, /* O */
    {0x7F, 0x09, 0x09, 0x09, 0x06}, /* P */
    {0x3E, 0x41, 0x51, 0x21, 0x5E}, /* Q */
    {0x7F, 0x09, 0x19, 0x29, 0x46}, /* R */
    {0x46, 0x49, 0x49, 0x49, 0x31}, /* S */
    {0x01, 0x01, 0x7F, 0x01, 0x01}, /* T */
    {0x3F, 0x40, 0x40, 0x40, 0x3F}, /* U */
    {0x1F, 0x20, 0x40, 0x20, 0x1F}, /* V */
    {0x3F, 0x40, 0x38, 0x40, 0x3F}, /* W */
    {0x63, 0x14, 0x08, 0x14, 0x63}, /* X */
    {0x07, 0x08, 0x70, 0x08, 0x07}, /* Y */
    {0x61, 0x51, 0x49, 0x45, 0x43}, /* Z */
    {0x00, 0x7F, 0x41, 0x41, 0x00}, /* [ */
    {0x02, 0x04, 0x08, 0x10, 0x20}, /* backslash */
    {0x00, 0x41, 0x41, 0x7F, 0x00}, /* ] */
    {0x04, 0x02, 0x01, 0x02, 0x04}, /* ^ */
    {0x40, 0x40, 0x40, 0x40, 0x40}, /* _ */
    {0x00, 0x01, 0x02, 0x04, 0x00}, /* ` */
    {0x20, 0x54, 0x54, 0x54, 0x78}, /* a */
    {0x7F, 0x48, 0x44, 0x44, 0x38}, /* b */
    {0x38, 0x44, 0x44, 0x44, 0x20}, /* c */
    {0x38, 0x44, 0x44, 0x48, 0x7F}, /* d */
    {0x38, 0x54, 0x54, 0x54, 0x18}, /* e */
    {0x08, 0x7E, 0x09, 0x01, 0x02}, /* f */
    {0x0C, 0x52, 0x52, 0x52, 0x3E}, /* g */
    {0x7F, 0x08, 0x04, 0x04, 0x78}, /* h */
    {0x00, 0x44, 0x7D, 0x40, 0x00}, /* i */
    {0x20, 0x40, 0x44, 0x3D, 0x00}, /* j */
    {0x7F, 0x10, 0x28, 0x44, 0x00}, /* k */
    {0x00, 0x41, 0x7F, 0x40, 0x00}, /* l */
    {0x7C, 0x04, 0x18, 0x04, 0x78}, /* m */
    {0x7C, 0x08, 0x04, 0x04, 0x78}, /* n */
    {0x38, 0x44, 0x44, 0x44, 0x38}, /* o */
    {0x7C, 0x14, 0x14, 0x14, 0x08}, /* p */
    {0x08, 0x14, 0x14, 0x18, 0x7C}, /* q */
    {0x7C, 0x08, 0x04, 0x04, 0x08}, /* r */
    {0x48, 0x54, 0x54, 0x54, 0x20}, /* s */
    {0x04, 0x3F, 0x44, 0x40, 0x20}, /* t */
    {0x3C, 0x40, 0x40, 0x20, 0x7C}, /* u */
    {0x1C, 0x20, 0x40, 0x20, 0x1C}, /* v */
    {0x3C, 0x40, 0x30, 0x40, 0x3C}, /* w */
    {0x44, 0x28, 0x10, 0x28, 0x44}, /* x */
    {0x0C, 0x50, 0x50, 0x50, 0x3C}, /* y */
    {0x44, 0x64, 0x54, 0x4C, 0x44}, /* z */
    {0x00, 0x08, 0x36, 0x41, 0x00}, /* { */
    {0x00, 0x00, 0x7F, 0x00, 0x00}, /* | */
    {0x00, 0x41, 0x36, 0x08, 0x00}, /* } */
    {0x08, 0x08, 0x2A, 0x1C, 0x08}, /* ~ */
    {0x00, 0x06, 0x09, 0x09, 0x06}, /* DEL */
};

/* ------------------------------------------------------------------ */
/* bus                                                                 */
/* ------------------------------------------------------------------ */

static int oled_write(const uint8_t *data, size_t len)
{
    /* A whole-frame transfer is 1025 bytes: at 100 kHz that alone takes ~92 ms,
     * so it needs a far longer timeout than a two-byte command. */
    const int tmo = (len > 64u) ? 200 : I2C_TIMEOUT_MS;

    if (!s_present) {
        return -1;
    }
    for (int attempt = 0; attempt < 3; attempt++) {
        if (i2c_master_transmit(s_dev, data, len, tmo) == ESP_OK) {
            return 0;
        }
    }
    return -1;
}

/* Count how many short transfers succeed at a given clock rate.  Done before
 * the real device handle is created, so the bus is bare except for the panel. */
static int try_speed(int addr, int hz)
{
    i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address  = (uint16_t)addr,
        .scl_speed_hz    = hz,
    };
    i2c_master_dev_handle_t dev;
    int                     ok = -1;
    static const uint8_t    nop[2] = { 0x00, 0xE3 };   /* NOP command */

    if (i2c_master_bus_add_device(s_bus, &cfg, &dev) != ESP_OK) {
        return -1;
    }
    ok = 0;
    for (int i = 0; i < 24; i++) {
        if (i2c_master_transmit(dev, nop, sizeof(nop), 8) == ESP_OK) {
            ok++;
        }
    }
    i2c_master_bus_rm_device(dev);
    return ok;
}

static int oled_cmd_list(const uint8_t *cmds, size_t n)
{
    uint8_t buf[32];

    if (n > 31u) {
        return -1;
    }
    buf[0] = 0x00;
    memcpy(&buf[1], cmds, n);
    return oled_write(buf, n + 1);
}

static int flush_raw(void);

/* fast = true during background recovery: skip the slow power-up wait, the
 * clock-rate sweep and the address scan.  A recovery attempt must cost tens of
 * milliseconds, not a second, because it runs inside the report loop. */
static int oled_hw_init(bool fast)
{
    /* Tear down whatever a previous attempt left behind.  After the panel loses
     * power the bus and device handles can be stale, and reusing them would
     * fail forever. */
    if (s_dev != NULL) {
        i2c_master_bus_rm_device(s_dev);
        s_dev = NULL;
    }
    if (s_bus != NULL) {
        i2c_del_master_bus(s_bus);
        s_bus = NULL;
    }
    s_present = false;

    int scl_gpio = s_scl_gpio;
    int sda_gpio = s_sda_gpio;

    i2c_master_bus_config_t bus_cfg = {
        .i2c_port                     = I2C_NUM_0,
        .sda_io_num                   = sda_gpio,
        .scl_io_num                   = scl_gpio,
        .clk_source                   = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt            = 7,
        .flags.enable_internal_pullup = true,
    };

    if (i2c_new_master_bus(&bus_cfg, &s_bus) != ESP_OK) {
        ESP_LOGE(TAG, "i2c bus init failed");
        s_bus = NULL;
        return -1;
    }

    /* The panel needs a few ms after VCC before it answers; probing straight
     * out of i2c_new_master_bus gives false negatives on a cold start. */
    vTaskDelay(pdMS_TO_TICKS(fast ? 20 : 200));

    int addr = -1;

    for (int attempt = 0; attempt < (fast ? 1 : 3) && addr < 0; attempt++) {
        if (i2c_master_probe(s_bus, OLED_ADDR_1, I2C_TIMEOUT_MS) == ESP_OK) {
            addr = OLED_ADDR_1;
        } else if (i2c_master_probe(s_bus, OLED_ADDR_2, I2C_TIMEOUT_MS) == ESP_OK) {
            addr = OLED_ADDR_2;
        }
        if (addr < 0 && !fast) {
            vTaskDelay(pdMS_TO_TICKS(20));
        }
    }

    if (addr < 0 && !fast) {
        /* Walk the whole 7-bit range so the log says whether the bus is dead
         * (wiring / power / pull-ups) or simply carrying a different device. */
        int found = 0;

        for (int a = 0x08; a < 0x78; a++) {
            if (i2c_master_probe(s_bus, (uint16_t)a, 5) == ESP_OK) {
                ESP_LOGW(TAG, "i2c device present at 0x%02x", a);
                found++;
                if (a == OLED_ADDR_1 || a == OLED_ADDR_2) {
                    addr = a;
                }
            }
        }
        if (found == 0) {
            ESP_LOGW(TAG, "bus silent on scl=%d sda=%d -- check VCC/GND, "
                     "swap SCL/SDA, or external 4.7k pull-ups", scl_gpio, sda_gpio);
        }
    }

    if (addr < 0) {
        i2c_del_master_bus(s_bus);
        s_bus = NULL;
        return -1;
    }

    /* Find the fastest clock this particular panel can actually sustain.  The
     * two boards are the same module but one is far more marginal, so a fixed
     * rate is either needlessly slow on the good board or unreliable on the
     * bad one.  Probe high to low and keep the first rate that is essentially
     * clean.  Recovery skips the sweep and uses the conservative rate. */
    int              chosen   = 0;
    static const int speeds[] = { 400000, 200000, 100000 };

    if (fast) {
        chosen = 100000;
    } else {
        for (int i = 0; i < 3; i++) {
            int ok = try_speed(addr, speeds[i]);

            ESP_LOGI(TAG, "%d Hz: %d/24 transfers ok", speeds[i], ok);
            if (ok >= 23) {
                chosen = speeds[i];
                break;
            }
        }
        if (chosen == 0) {
            chosen = 100000;
            ESP_LOGW(TAG, "nothing probed clean; falling back to 100 kHz");
        }
    }

    i2c_device_config_t dev_cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address  = (uint16_t)addr,
        .scl_speed_hz    = chosen,
    };

    if (i2c_master_bus_add_device(s_bus, &dev_cfg, &s_dev) != ESP_OK) {
        ESP_LOGE(TAG, "add device failed");
        s_dev = NULL;
        return -1;
    }
    s_present = true;

    static const uint8_t init_seq[] = {
        0xAE,              /* display off        */
        0xD5, 0x80,        /* clock divide       */
        0xA8, 0x3F,        /* multiplex 64       */
        0xD3, 0x00,        /* display offset     */
        0x40,              /* start line 0       */
        0x8D, 0x14,        /* charge pump on     */
        0x20, 0x00,        /* horizontal mode    */
        0xA1,              /* segment remap      */
        0xC8,              /* COM scan reversed  */
        0xDA, 0x12,        /* COM pins           */
        0x81, 0xCF,        /* contrast           */
        0xD9, 0xF1,        /* precharge          */
        0xDB, 0x40,        /* VCOM               */
        0xA4,              /* resume from RAM    */
        0xA6,              /* normal (not invert)*/
        0xAF,              /* display on         */
    };

    if (oled_cmd_list(init_seq, sizeof(init_seq)) != 0) {
        ESP_LOGE(TAG, "init sequence failed");
        s_present = false;
        return -1;
    }

    if (!fast) {
        oled_clear();      /* startup: blank the panel */
    }
    /* On recovery keep the framebuffer, so the screen lights up showing the
     * current numbers instead of an empty page. */
    flush_raw();

    ESP_LOGI(TAG, "ssd1306 at 0x%02x  scl=%d sda=%d  %d Hz", addr, scl_gpio, sda_gpio, chosen);
    return 0;
}

int oled_init(int scl_gpio, int sda_gpio)
{
    s_scl_gpio = scl_gpio;
    s_sda_gpio = sda_gpio;

    if (oled_hw_init(false) != 0) {
        /* Do not fail the program: the panel may simply be unplugged.  Keep
         * retrying in the background so it lights up if power returns. */
        s_offline       = true;
        s_next_retry_us = esp_timer_get_time() + RETRY_US;
        ESP_LOGW(TAG, "no panel yet -- computing continues, retry every %d s",
                 (int)(RETRY_US / 1000000));
        return -1;
    }
    s_offline     = false;
    s_consec_fail = 0;
    return 0;
}

bool oled_present(void)
{
    return s_present;
}

void oled_clear(void)
{
    memset(s_fb, 0, sizeof(s_fb));
}

void oled_text(int row, int col, const char *s)
{
    if (row < 0 || row >= OLED_ROWS || s == NULL) {
        return;
    }
    for (int i = 0; s[i] != '\0' && col + i < OLED_COLS; i++) {
        unsigned c = (unsigned char)s[i];

        if (c < 0x20u || c > 0x7Fu) {
            c = '?';
        }
        const uint8_t *g = s_font[c - 0x20u];
        int            x = (col + i) * 6;

        for (int k = 0; k < 5; k++) {
            s_fb[row][x + k] = g[k];
        }
        s_fb[row][x + 5] = 0x00;
    }
}

void oled_printf(int row, const char *fmt, ...)
{
    char    buf[OLED_COLS + 1];
    va_list ap;

    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    oled_text(row, 0, buf);
}

/* Pushes the framebuffer to the panel.  Pure I/O, no policy: returns 0 if the
 * whole frame landed, -1 otherwise. */
static int flush_raw(void)
{
    static uint8_t buf[OLED_W * (OLED_HEIGHT / 8) + 1];

    if (!s_present) {
        return -1;
    }

    /* Horizontal addressing + a column/page window means the whole 1 KB
     * framebuffer goes out as ONE data transfer instead of eight page writes.
     * 32 bus transactions become 2, which is the single biggest reliability
     * win available in software: fewer transfers, fewer chances to NACK. */
    static const uint8_t window[] = {
        0x00,                    /* control byte: command stream */
        0x21, 0x00, 0x7F,        /* column 0..127 */
        0x22, 0x00, 0x07,        /* page 0..7     */
    };

    if (oled_write(window, sizeof(window)) != 0) {
        return -1;
    }

    buf[0] = 0x40;               /* control byte: data stream */
    memcpy(&buf[1], s_fb, OLED_W * (OLED_HEIGHT / 8));
    if (oled_write(buf, sizeof(buf)) != 0) {
        return -1;
    }
    return 0;
}

void oled_flush(void)
{
    if (s_offline) {
        int64_t now = esp_timer_get_time();

        if (now < s_next_retry_us) {
            return;              /* quiet: do not touch a bus that may be shorted */
        }
        s_next_retry_us = now + RETRY_US;
        if (oled_hw_init(true) == 0) {
            ESP_LOGI(TAG, "panel is back");
            s_offline     = false;
            s_consec_fail = 0;
        }
        return;                  /* one attempt per call, never a burst */
    }

    if (!s_present) {
        return;
    }

    if (flush_raw() == 0) {
        s_consec_fail = 0;
        return;
    }

    s_consec_fail++;
    if (s_consec_fail < MAX_BAD_FRAMES) {
        return;
    }

    /* Give up on the bus rather than keep paying timeouts.  An unpowered panel
     * can hold SDA low, and every transfer then waits the full timeout --
     * doing that once per second would quietly throttle the report loop. */
    s_offline       = true;
    s_next_retry_us = esp_timer_get_time() + RETRY_US;
    ESP_LOGW(TAG, "panel lost after %d bad frames -- computing continues, retry every %d s",
             s_consec_fail, (int)(RETRY_US / 1000000));
}
