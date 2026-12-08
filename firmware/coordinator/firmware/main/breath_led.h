#pragma once

/*
 * 板载 LED 呼吸灯：慢节奏、柔顺渐变的呼吸光（正弦 + gamma 校正），替代闪烁。
 */
#define BREATH_GPIO 2   /* 板载 LED（经典 ESP32 通常是 GPIO2） */

void breath_led_init(void);
