#include "breath_led.h"

#include "driver/ledc.h"
#include <math.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

/* 呼吸周期约 4 秒（慢节奏），50Hz 更新 */
#define BREATH_STEP  0.03f

static void breath_task(void *arg)
{
    float phase = 0.0f;
    while (1) {
        /* 呼吸曲线：正弦 0~1，再用 gamma^3 校正，让明暗过渡更柔顺自然 */
        float b = 0.5f + 0.5f * sinf(phase);
        float gamma = b * b * b;
        uint32_t duty = (uint32_t)(gamma * 8191.0f);   /* 13-bit 分辨率 */
        ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, duty);
        ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0);

        phase += BREATH_STEP;
        if (phase > 2.0f * 3.1415926f) {
            phase -= 2.0f * 3.1415926f;
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

void breath_led_init(void)
{
    ledc_timer_config_t timer = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .duty_resolution = LEDC_TIMER_13_BIT,
        .timer_num = LEDC_TIMER_0,
        .freq_hz = 5000,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ledc_timer_config(&timer);

    ledc_channel_config_t ch = {
        .gpio_num = BREATH_GPIO,
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = LEDC_CHANNEL_0,
        .timer_sel = LEDC_TIMER_0,
        .duty = 0,
        .hpoint = 0,
    };
    ledc_channel_config(&ch);

    xTaskCreatePinnedToCore(breath_task, "breath", 2048, NULL, 5, NULL, 1);
}
