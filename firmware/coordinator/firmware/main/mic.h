#pragma once

#include <stdint.h>

/*
 * 声波自然计算：I2S 数字麦克风（INMP441）采集声波，三进制切片（tri_quant
 * 自适应阈值）把每个采样切成 L/C/R 三态。声波本身就是计算 —— 切片只是显现。
 *
 * 实际接线：SD(DOUT)=26  SCK(BCLK)=22  WS(LRCLK)=33
 */
#define MIC_BCLK 22
#define MIC_WS   33
#define MIC_DIN  26
#define MIC_BUF  240

/* 初始化 I2S 麦克风 + 三进制切片器。返回 0 成功，-1 失败（继续无麦克风运行）。 */
int mic_init(void);

/* 读一批采样并切片。返回最新三进制符号（0=L, 1=C, 2=R），-1 表示无数据。 */
int mic_sample(void);

/* 声波历史（供绘制）：返回已记录采样数。 */
int mic_wave_count(void);

/* 第 i 个采样（i=0 最旧）的原始值和三进制符号。 */
int16_t mic_wave_val(int i);
uint8_t mic_wave_tri(int i);

/* 最新一个采样的原始值（供声波驱动 Lorenz 用）。 */
int16_t mic_wave_last(void);

/* 最近一帧采样（供声/音分离用）。 */
int mic_frame_len(void);
const int16_t *mic_frame_data(void);
