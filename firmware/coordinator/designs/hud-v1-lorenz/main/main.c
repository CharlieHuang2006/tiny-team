#include "lcd.h"
#include "gfx.h"
#include "boot_anim.h"
#include "hud.h"

#include "esp_log.h"

static const char *TAG = "main";

void app_main(void)
{
    ESP_LOGI(TAG, "ternary-hud: 三进制 Lorenz 混沌计算单元启动");

    esp_err_t err = lcd_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "LCD 初始化失败: %s", esp_err_to_name(err));
        return;
    }

    gfx_init(lcd_fb(), LCD_W, LCD_H);

    boot_anim_run();
    hud_run();
}
