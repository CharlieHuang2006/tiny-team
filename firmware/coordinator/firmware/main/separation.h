#pragma once

#include <stdint.h>

/*
 * 声/音分离：Goertzel 算法检测 8 个频率的能量，算「主频集中度」。
 *   - 音（单波/音乐）：能量集中在少数频率 → 集中度高 → tone 大
 *   - 声（杂波/噪音）：能量分散宽带 → 集中度低 → noise 大
 */
#define SEP_FREQS 8

typedef struct {
    float tone;          /* 音占比 [0,1]：主频集中度 */
    float noise;         /* 声占比 [0,1]：宽带分散度 */
    float max_energy;    /* 最强频率能量 */
    float total_energy;  /* 总能量 */
} separation_t;

void separation_process(const int16_t *samples, int n, separation_t *out);
