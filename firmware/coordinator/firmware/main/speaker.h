#pragma once

/*
 * 扬声器：DAC1(GPIO25) 输出混沌调制音频。
 * Lorenz 混沌状态 x 调制音频频率（300~2300Hz），把混沌「具像化」成声音。
 */
#define SPK_GPIO 25

/* 初始化 DAC + 音频输出 task（固定在 core1，不打扰 core0 的渲染）。 */
void speaker_init(void);

/* 更新混沌状态，音频频率随之调制。 */
void speaker_set_chaos(float x, float y, float z);
