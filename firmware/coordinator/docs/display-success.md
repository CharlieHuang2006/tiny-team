# 屏幕显示成功案例 ✅（2026-11-26）

ST7789 1.14" 屏（TENSTAR T-Display，经典 ESP32）**竖屏显示**的成功配置。

## 目标

- 屏幕物理：**东西 1.5cm（135 像素）× 南北 2.5cm（240 像素）**，竖屏
- 显示方向：竖屏（东西 135 宽、南北 240 高）

## 成功参数（完整）

| 参数 | 值 | 说明 |
|---|---|---|
| swap_xy | **不调用** | MV=0，竖屏原始方向，不旋转 |
| gap（colstart, rowstart） | **(52, 40)** | 135 列居中 240 列、240 行居中 320 行 |
| 软件变换 | **转置** `px=y, py=x` | `s_phys[x*135+y] = s_fb[y*240+x]` |
| draw_bitmap | **(0, 0, 135, 240)** | 物理尺寸：135 列 × 240 行 |
| SPI 时钟 | **20MHz** | 40MHz 会花屏 |
| invert_color | true | ST7789 需反转 |
| 逻辑分辨率 | 240×135 | 上层代码横屏设计，转置后竖屏显示 |

## 关键理解

1. ST7789 显存是 **240 列 × 320 行**，屏幕只是其中 **135×240 的窗口**，且不贴 (0,0)：
   - 列偏移 colstart = (240−135)/2 = **52**
   - 行偏移 rowstart = (320−240)/2 = **40**
2. **竖屏显示 = 不 swap_xy**（MV=0），直接画进 135×240 窗口。
3. 上层逻辑按横屏 240×135 设计，用**软件转置旋转 90°** 输出竖屏 135×240。
4. `draw_bitmap` 传的是**物理尺寸**（135 列 × 240 行），不是逻辑尺寸（240×135）。

## 代码位置

- `firmware/main/display/lcd.h` — LCD_W/LCD_H、LCD_PHYS_W/LCD_PHYS_H、LCD_X_GAP/LCD_Y_GAP
- `firmware/main/display/lcd.c` — `lcd_init()`（无 swap_xy）、`lcd_flush()`（转置）

```c
// lcd_flush() 核心
for (int y = 0; y < LCD_H; y++)          // 135
    for (int x = 0; x < LCD_W; x++)      // 240
        s_phys[x * LCD_PHYS_W + y] = s_fb[y * LCD_W + x];
esp_lcd_panel_draw_bitmap(s_panel, 0, 0, LCD_PHYS_W, LCD_PHYS_H, s_phys);
```
