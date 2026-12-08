# 硬件档案 — 目标板子（三进制 Lorenz 混沌计算单元）

> 本文件只记录**目标板子**（经典 ESP32 + 彩色屏）。
> ⚠️ 不要动「双 S3 矩阵」的两块板子（chaos_slice / trimatrix 的双板耦合项目）。

## 一、板子型号

- **TENSTAR T-Display ESP32-D0WD**（ESP32 屏幕一体化板）
- 屏幕：**1.14 inch 彩色 LCD**（ST7789，240×135，SPI，RGB565）
- USB 转串口芯片：**CH9102**

## 二、如何认出这块板子（与其他板子的区别）

| 项 | 目标板子 | 双 S3 矩阵板（勿动） |
|---|---|---|
| 芯片 | **经典 ESP32**（ESP32-D0WDQ6） | ESP32-S3 |
| 串口设备 | `/dev/cu.usbserial-COORD` | `/dev/cu.usbmodem-A`、`/dev/cu.usbmodem-B` |
| USB 转串口芯片 | **CH9102** | 原生 USB-Serial-JTAG |
| 屏幕 | ST7789 彩色 LCD（240×135） | SSD1306 单色 OLED |

## 二、芯片信息（esptool 实测，2026-11-26）

```
Serial port:        /dev/cu.usbserial-COORD
Chip type:          ESP32-D0WDQ6 (revision v1.1)
CPU:                Dual Core Xtensa LX6 @ 240MHz（Wi-Fi + BT）
Crystal frequency:  40MHz
MAC:                02:00:00:00:00:01
```

## 三、Flash

```
Manufacturer:        0x85
Device:              0x2018
Detected flash size: 16MB
Flash voltage:       3.3V（由 strapping pin 决定）
```

## 四、USB 转串口

```
芯片:     CH340
VID/PID:  1a86 / 55d4
Serial:   5B34014625
设备节点: /dev/cu.usbserial-COORD
```

## 五、屏幕（ST7789）

- 型号：**ST7789 1.14 寸彩色 LCD**（物理像素 135×240，SPI，RGB565）
- 引脚（已验证）：MOSI=19  SCLK=18  CS=5  DC=16  RST=23  BL(背光)=4
- offset：colstart=52、rowstart=40（见 `display/lcd.h` 的 `LCD_X_GAP`/`LCD_Y_GAP`）
- SPI 时钟：20MHz（40MHz 会花屏）
- 驱动：ESP-IDF 自带 `esp_lcd` + `esp_lcd_panel_st7789`（无需外部库）
- **方向（成功配置）**：屏幕物理竖屏（135 宽 × 240 高），**不 swap_xy**（MV=0 原始方向），上层逻辑按横屏 240×135 设计、用软件转置旋转 90° 竖屏显示。详见 [display-success.md](display-success.md) 和 [display-failures/](display-failures/)

## 六、命令备忘

```bash
# 读芯片信息（确认是这块板子，不是 S3）
esptool.py --port /dev/cu.usbserial-COORD chip_id
esptool.py --port /dev/cu.usbserial-COORD flash_id

# 烧写（ESP-IDF 方式，经典 ESP32 target=esp32）
source ~/esp/esp-idf/export.sh
idf.py set-target esp32
idf.py -p /dev/cu.usbserial-COORD flash monitor
```

## 七、扩展外设（2026-11-26 新增）

### 屏幕模块（显示模组）物理尺寸与引脚

屏幕是一块 **2.5cm × 1.5cm 的横向长方形**（宽 2.5cm，高 1.5cm，比例 5:3）。

```
  3.3V ───────────── G        ← 顶边 2.5cm（宽）
   │                  │
  5V ────────────── 3.3V      ← 底边，左边高 1.5cm
```

四角引脚：

| 位置 | 针脚 |
|---|---|
| 左上角 | 3.3V |
| 右上角 | G（GND） |
| 左下角 | 5V |
| 右下角 | 3.3V |

- 顶边（3.3V → G）= **2.5cm**（宽）
- 左边（3.3V → 5V）= **1.5cm**（高）

### 扬声器（2S 母头）

- 连接：板载 **2S 母头**（JST 2 针）
- 类型：小扬声器（单声道）
- 驱动建议：DAC（GPIO25 = DAC1 / GPIO26 = DAC2）输出模拟音频，或用 LEDC PWM

### 麦克风（六针脚，INMP441 类 I2S 数字麦克风）

| 针脚 | 接线 |
|---|---|
| L/R | GND（接地 = 左声道） |
| GND | GND |
| VDD | 3.3V |
| SCK（位时钟 BCLK） | 空闲 GPIO（I2S） |
| WS（字选择 LRCLK） | 空闲 GPIO（I2S） |
| SD（数据 DOUT） | 空闲 GPIO（I2S） |

> 经典 ESP32 已用引脚：19(MOSI) 18(SCLK) 5(CS) 16(DC) 23(RST) 4(背光)。
> 空闲可用：0 2 12 13 14 15 21 22 25 26 27 32 33 34 35 36 39。
> 建议（I2S0）：SCK=GPIO26、WS=GPIO27、SD=GPIO32；扬声器用 DAC1=GPIO25。
