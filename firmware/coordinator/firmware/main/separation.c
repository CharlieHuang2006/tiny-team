#include "separation.h"
#include <math.h>

/* 检测频率（对数分布 100~2500Hz，覆盖人声/大提琴/风扇噪声的关键频段） */
static const float freq_table[SEP_FREQS] = {
    100.0f, 160.0f, 250.0f, 400.0f, 640.0f, 1000.0f, 1600.0f, 2500.0f
};

#define SEP_RATE 16000.0f

/* Goertzel 算法：检测 freq 在样本里的能量。 */
static float goertzel(const int16_t *samples, int n, float freq)
{
    float omega = 2.0f * 3.1415926f * freq / SEP_RATE;
    float coeff = 2.0f * cosf(omega);
    float s0 = 0.0f, s1 = 0.0f, s2 = 0.0f;
    for (int i = 0; i < n; i++) {
        s0 = (float)samples[i] / 32768.0f + coeff * s1 - s2;
        s2 = s1;
        s1 = s0;
    }
    return s1 * s1 + s2 * s2 - coeff * s1 * s2;
}

void separation_process(const int16_t *samples, int n, separation_t *out)
{
    if (n <= 0) {
        out->tone = 0.5f;
        out->noise = 0.5f;
        out->max_energy = 0.0f;
        out->total_energy = 0.0f;
        return;
    }

    float max_e = 0.0f, total_e = 0.0f;
    for (int i = 0; i < SEP_FREQS; i++) {
        float e = goertzel(samples, n, freq_table[i]);
        if (e > max_e) max_e = e;
        total_e += e;
    }
    out->max_energy = max_e;
    out->total_energy = total_e;

    /* 集中度 = 最强 / 平均。1 = 完全平坦（纯噪声），SEP_FREQS = 完全集中（纯单波） */
    if (total_e > 0.0001f) {
        float concentration = max_e / (total_e / SEP_FREQS);
        float tone = (concentration - 1.0f) / (SEP_FREQS - 1.0f);
        out->tone = fminf(fmaxf(tone, 0.0f), 1.0f);
        out->noise = 1.0f - out->tone;
    } else {
        out->tone = 0.5f;
        out->noise = 0.5f;
    }
}
