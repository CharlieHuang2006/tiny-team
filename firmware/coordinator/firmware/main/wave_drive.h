#pragma once

#include "core/chaos.h"

/*
 * 声波驱动的 Lorenz：让介质（声波）的动力学参与计算 —— 跨 boardy 说的天花板。
 *
 *     dx/dt = σ(y−x) + a·w(t)
 *     dy/dt = x(ρ−z) − y
 *     dz/dt = xy − βz
 *
 * w(t) 是麦克风实时采样（归一化到 [−1,1]），a 是声波驱动强度。
 * 声波不是被切片后就丢掉的旁观者，它直接改变 Lorenz 的动力学——轨迹的一部分来自介质本身。
 */
typedef struct {
    lz_state_f_t s;
    float wave;      /* 当前声波采样 [-1,1] */
    float a;         /* 声波驱动强度 */
} wave_lorenz_t;

void wave_lorenz_init(wave_lorenz_t *w, float a);
void wave_lorenz_step(wave_lorenz_t *w, float dt);
