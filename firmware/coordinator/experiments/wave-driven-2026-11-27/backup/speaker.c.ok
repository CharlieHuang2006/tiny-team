#include "speaker.h"

#include "driver/dac_continuous.h"
#include "esp_log.h"
#include <math.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "speaker";

static dac_continuous_handle_t s_dac;
static volatile float s_x, s_y, s_z;

#define SPK_RATE   20000      /* DAC 转换频率 20kHz（DAC_DIGI 最低 ~19.6kHz） */
#define SPK_CHUNK  2000       /* 0.1 秒 */

static void spk_task(void *arg)
{
    float phase = 0.0f;
    uint8_t buf[SPK_CHUNK];
    while (1) {
        float x = s_x;
        float freq = 300.0f + (x + 25.0f) * 40.0f;   /* Lorenz x 调制频率 300~2300Hz */
        if (freq < 50.0f) freq = 50.0f;
        for (int i = 0; i < SPK_CHUNK; i++) {
            phase += 2.0f * 3.1415926f * freq / (float)SPK_RATE;
            if (phase > 2.0f * 3.1415926f) phase -= 2.0f * 3.1415926f;
            buf[i] = (uint8_t)(128 + 100.0f * sinf(phase));
        }
        /* 阻塞加载到 DMA，DMA 后台输出（不占 CPU），看门狗自然能喂 */
        dac_continuous_write(s_dac, buf, SPK_CHUNK, NULL, 200);
    }
}

void speaker_init(void)
{
    dac_continuous_config_t cfg = {
        .chan_mask = DAC_CHANNEL_MASK_CH0,   /* DAC1 = GPIO25 */
        .desc_num = 8,
        .buf_size = 256,
        .freq_hz = SPK_RATE,
        .offset = 0,
        .clk_src = DAC_DIGI_CLK_SRC_DEFAULT,
        .chan_mode = DAC_CHANNEL_MODE_SIMUL,
    };
    if (dac_continuous_new_channels(&cfg, &s_dac) != ESP_OK) {
        ESP_LOGW(TAG, "DAC continuous 初始化失败（扬声器未接?）");
        return;
    }
    dac_continuous_enable(s_dac);
    xTaskCreatePinnedToCore(spk_task, "spk", 4096, NULL, 5, NULL, 1);
    ESP_LOGI(TAG, "混沌音频输出就绪 (DAC1=GPIO%d, %dHz)", SPK_GPIO, SPK_RATE);
}

void speaker_set_chaos(float x, float y, float z)
{
    s_x = x;
    s_y = y;
    s_z = z;
}

