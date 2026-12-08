#pragma once

/*
 * 最最微型的 TinyML：单层感知器（3 输入 → 1 输出），只有 4 个参数（3 权重 + 1 偏置）。
 *
 * 输入：三进制符号流的 L/C/R 占比（3 维特征）
 * 输出：sigmoid → [0,1]，越接近 1 越像「音（单波）」，越接近 0 越像「声（杂波）」
 * 训练：在线梯度下降（MSE 损失）
 */
typedef struct {
    float w[3];   /* 权重 */
    float b;      /* 偏置 */
} tinyml_t;

void  tinyml_init(tinyml_t *m);
float tinyml_forward(tinyml_t *m, const float *x);
void  tinyml_train(tinyml_t *m, const float *x, float target, float lr);
