# 尝试：声波驱动 Lorenz（跨天花板）

日期：2026-11-27。目标：让**声波（介质本身的动力学）参与计算**，而不是代码写死的 Lorenz。

## boardy 说的天花板

> 现在的实验是「两个把动力学写死的系统，靠数字链路能互相锁住」——这是同步实验，还没跨到「用物理过程计算」。跨过去的那一步是让动力学来自介质本身，不是代码。

## 本次尝试

把麦克风采到的**真实声波**直接作为 Lorenz 方程的驱动项：

```
dx/dt = σ(y−x) + a·w(t)     ← 声波 w(t) 驱动 x 方向
dy/dt = x(ρ−z) − y
dz/dt = xy − βz
```

- `a = 3.0` 是声波驱动强度（`wave_lorenz_init(&wl, 3.0f)`）
- `w(t)` 是麦克风最新采样归一化到 [−1,1]（`mic_wave_last()/32768`）
- 声波在一步内保持不变（零阶保持，与 chaos.c 的 partner state 一致）

**关键差别**：之前声波只是被切片后就丢掉的旁观者；现在声波直接改变 Lorenz 的动力学——轨迹的一部分来自介质本身。

## 改动文件

- 新增 `wave_drive.c/h`：声波驱动的 Lorenz（RK4，x 方程加声波项）
- `cosmos.c`：`lz` 换成 `wave_lorenz_t wl`，每帧先 `mic_sample()` 再驱动
- `mic.h/c`：加 `mic_wave_last()` 返回最新采样

## 怎么验证

对着麦克风说话 / 吹气，看屏幕上的 Lorenz 吸引子轨迹有没有**随声音改变**：
- 声波强时，轨迹被驱动项推开（形状偏离标准蝴蝶）
- 静默时，轨迹回到标准 Lorenz 蝴蝶（a·w ≈ 0）

## 判定标准

- **成功**：轨迹明显随声波变化（声波能量高时偏离、安静时回归）→ 动力学部分来自介质，跨过了天花板的第一步
- **失败**：轨迹几乎不随声波变化（a=3 太弱，或声波采样太弱）→ 记录失败案例，调整 a 或换方案

## 退回点

`backup/` 里有成功状态的固件源码（`.ok` 后缀）。失败时：

```sh
cp backup/cosmos.c.ok ../../firmware/main/cosmos.c
cp backup/mic.h.ok      ../../firmware/main/mic.h
cp backup/CMakeLists.txt.ok ../../firmware/main/CMakeLists.txt
# speaker.c.ok、wave_drive.c 删除
# 重烧即可退回「聆听万物」成功状态
```

## 失败案例记录（留待填写，三行模板）

- 输入：
- 动作：
- 判别变量：
