#pragma once

#include <stdint.h>
#include "esp_err.h"
#include "driver/spi_master.h"

/*
 * ST7789 240x135 彩色 LCD（TENSTAR T-Display / LilyGO T-Display 兼容引脚）。
 *
 * 接线（T-Display 1.14" 标准，若你的板子丝印不同，改这里）：
 *   MOSI=19  SCLK=18  CS=5  DC=16  RST=23  BL(背光)=4
 *
 * 方向说明：
 *   这块屏默认（MV=0）是竖屏（135 宽 x 240 高）。为了横屏显示，固件
 *   swap_xy(true) 旋转 90°，并在 lcd_flush() 里做软件旋转。上层（gfx/HUD）
 *   始终工作在横屏逻辑坐标 240x135，无需关心物理旋转。
 */
#define LCD_W        240
#define LCD_H        135
#define LCD_PHYS_W   135     /* swap_xy 后物理 framebuffer 宽 */
#define LCD_PHYS_H   240     /* swap_xy 后物理 framebuffer 高 */
#define LCD_MOSI     19
#define LCD_SCLK     18
#define LCD_CS       5
#define LCD_DC       16
#define LCD_RST      23
#define LCD_BL       4
#define LCD_SPI_HOST SPI2_HOST

/*
 * ST7789 是 240x320 的控制器，1.14" 屏只用其中 135 列 x 240 行（竖屏窗口）。
 * 竖屏（不 swap_xy）：colstart=52（135 列居中），rowstart=40（240 行居中）。
 */
#define LCD_X_GAP    52
#define LCD_Y_GAP    40

/* 初始化 SPI + ST7789，分配 framebuffer，点亮背光。 */
esp_err_t lcd_init(void);

/* 返回逻辑 RGB565 framebuffer（240*135*2 字节），gfx 直接在里面画。 */
uint16_t *lcd_fb(void);

/* 把逻辑 framebuffer 旋转 90° 后整帧推送到屏幕。 */
void lcd_flush(void);

