# esp32-ternary-hud

把三进制项目（Lorenz 混沌 + 三进制量化，源自 `chaos_slice`）刷进**经典 ESP32 彩色屏板子**，
让它成为一台三进制 Lorenz 混沌计算单元，并配一个科技前卫风格（参考 multiagent HUD）的
开机动画 + 检测可视化界面。

> ⚠️ 目标板子是**经典 ESP32**（CH340 串口），**不是** ESP32-S3。
> 「双 S3 矩阵」（chaos_slice / trimatrix 双板耦合）不要动。

## 目录

```
esp32-ternary-hud/
├── README.md            # 本文件：项目总览 + 索引
├── docs/
│   ├── hardware.md      # 硬件档案（芯片 / 串口 / USB / Flash / 屏幕）
│   ├── display-success.md    # 屏幕显示成功案例 ✅
│   └── display-failures/     # 屏幕调屏失败案例总结
├── firmware/            # 固件源码（当前：COSMOS 万象可视化）
└── designs/             # 已保存的设计版本
    └── hud-v1-lorenz/   #   V1：Lorenz 相图 + 三进制符号流
```

## 硬件速览

- 芯片：ESP32-D0WDQ6 (rev v1.1)，双核 240MHz，40MHz 晶振
- Flash：16MB
- 串口：`/dev/cu.usbserial-COORD`（CH9102，VID 1a86 / PID 55d4）
- MAC：`02:00:00:00:00:01`
- 屏幕：ST7789 1.14" 240×135 彩色 LCD（横屏）

详见 [docs/hardware.md](docs/hardware.md)。

## 状态

- [x] 扫描串口、确认芯片（ESP32-D0WDQ6 rev v1.1，2026-11-26）
- [x] 建立项目文件夹 + 硬件档案
- [x] 确认屏幕：ST7789 1.14" 240×135（TENSTAR T-Display）
- [x] 移植三进制核心（chaos / ternary / couple / tri_quant / watch）
- [x] 开机动画（科技前卫风格，参考 multiagent HUD 配色）
- [x] V1 检测可视化界面（Lorenz 相图 + 三进制符号流）→ 已保存到 `designs/hud-v1-lorenz/`
- [x] 新设计 **COSMOS**（多彩抽象科技风，**反映计算进程**：Lorenz 吸引子轨迹实时绘制 + 三进制符号 L/C/R 驱动神经元/脉冲颜色 + Lorenz 状态驱动星系转速与流场）
- [x] 屏幕逆时针旋转、横向长方形显示
- [x] 花屏修复：SPI 时钟 40MHz → 20MHz
- [x] 神经元弯曲树突（二次贝塞尔曲线，仿神经细胞，非直线）
- [x] 声波自然计算：I2S 麦克风（INMP441）→ 三进制切片（tri_quant 自适应阈值）→ 底部波形以 L/C/R 三色显现
- [x] 硬件扩展记录：连接器引脚（3.3V/G/5V/3.3V）+ 扬声器（2S 母头）+ 六针脚麦克风（见 hardware.md §七）
- [x] 编译 + 烧写成功（LCD + 麦克风初始化通过）

## 编译 / 烧写

```bash
source ~/esp/esp-idf/export.sh
cd ~/esp/esp32-ternary-hud/firmware
idf.py build
idf.py -p /dev/cu.usbserial-COORD flash monitor
```

## 固件结构

```
firmware/main/
├── main.c           # 入口：lcd_init → boot_anim → cosmos
├── core/            # 三进制核心（platform-free，源自 chaos_slice）
│   ├── chaos.c/h    #   Lorenz 混沌（float RK4）
│   ├── ternary.c/h  #   三进制符号动力学（L/C/R）
│   ├── tri_quant.c/h#   三进制量化器
│   ├── couple*.c/h  #   双 Lorenz 耦合 + 帧协议
│   └── watch.c/h    #   观察者规则
├── display/
│   ├── lcd.c/h      #   ST7789 SPI 驱动（esp_lcd + swap_xy 横屏旋转）
│   ├── gfx.c/h      #   图形库（点/线/矩形/圆/文字）
│   └── font5x7.h    #   5x7 字体
├── boot_anim.c/h    # 开机动画
└── cosmos.c/h       # COSMOS 万象可视化（当前主界面）

# 已保存的设计
designs/hud-v1-lorenz/   # V1：Lorenz 相图 + 三进制符号流（含 hud.c/h）
```

