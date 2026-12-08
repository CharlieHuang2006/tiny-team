#include "mic.h"

#include "core/tri_quant.h"

#include "driver/i2s_std.h"
#include "esp_log.h"
#include <string.h>

static const char *TAG = "mic";

static i2s_chan_handle_t s_rx;
static triq_t s_q;
static int16_t s_hist[MIC_BUF];
static uint8_t s_tri[MIC_BUF];
static int     s_head, s_count;
static bool    s_ok;
static int16_t s_last_frame[64];
static int     s_last_frame_len = 0;

int mic_init(void)
{
    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
    if (i2s_new_channel(&chan_cfg, NULL, &s_rx) != ESP_OK) {
        ESP_LOGW(TAG, "no I2S channel (麦克风未接?)");
        return -1;
    }

    i2s_std_config_t std_cfg = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(16000),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = MIC_BCLK,
            .ws   = MIC_WS,
            .din  = MIC_DIN,
            .dout = I2S_GPIO_UNUSED,
            .invert_flags = { .mclk_inv = false, .bclk_inv = false, .ws_inv = false },
        },
    };
    if (i2s_channel_init_std_mode(s_rx, &std_cfg) != ESP_OK) {
        ESP_LOGW(TAG, "I2S std mode init failed");
        return -1;
    }
    i2s_channel_enable(s_rx);

    triq_init(&s_q);
    s_ok = true;
    ESP_LOGI(TAG, "声波三进制切片就绪 (INMP441, 16kHz, SCK=%d WS=%d SD=%d)", MIC_BCLK, MIC_WS, MIC_DIN);
    return 0;
}

int mic_sample(void)
{
    if (!s_ok) {
        return -1;
    }
    int16_t buf[64];
    size_t bytes = 0;
    if (i2s_channel_read(s_rx, buf, sizeof(buf), &bytes, 0) != ESP_OK || bytes < 2) {
        return -1;
    }
    int n = bytes / 2;
    if (n > 0 && n <= 64) {
        memcpy(s_last_frame, buf, n * sizeof(int16_t));
        s_last_frame_len = n;
    }
    int last = 1;
    for (int i = 0; i < n; i++) {
        float v = (float)buf[i] / 32768.0f;
        int tri = (int)triq_push(&s_q, v);   /* 0=L, 1=C, 2=R */
        s_hist[s_head] = buf[i];
        s_tri[s_head] = (uint8_t)tri;
        s_head = (s_head + 1) % MIC_BUF;
        if (s_count < MIC_BUF) {
            s_count++;
        }
        last = tri;
    }
    return last;
}

int mic_wave_count(void)
{
    return s_count;
}

int16_t mic_wave_val(int i)
{
    int idx = (s_head - s_count + i + 2 * MIC_BUF) % MIC_BUF;
    return s_hist[idx];
}

uint8_t mic_wave_tri(int i)
{
    int idx = (s_head - s_count + i + 2 * MIC_BUF) % MIC_BUF;
    return s_tri[idx];
}

int16_t mic_wave_last(void)
{
    if (s_count == 0) {
        return 0;
    }
    return s_hist[(s_head - 1 + MIC_BUF) % MIC_BUF];
}

int mic_frame_len(void)
{
    return s_last_frame_len;
}

const int16_t *mic_frame_data(void)
{
    return s_last_frame;
}
