# 设计 V1：Lorenz 相图 + 三进制符号流（已保存）

三进制 Lorenz 混沌计算单元的**第一版界面**，2026-11-26 保存归档。

## 内容

- **开机动画**：信号黄扫描线 → `TRIMATRIX` 逐字点亮（青/琥珀）→ 切角面板 + 自检进度条 → Lorenz 混沌蝴蝶 → `INIT OK`
- **主界面（HUD）**：
  - 左上 Lorenz 相图（x-y 吸引子，琥珀轨迹渐变）
  - 右上三进制符号流（L=青 / C=白 / R=琥珀，12×3 滚动矩阵）
  - 底部 X/Y/Z 数值 + 当前符号 + 熵 H1 + L/C/R 分布 + uptime/FPS

## 文件

- `boot_anim.c/h` — 开机动画
- `hud.c/h` — 主界面
- `display/gfx.c/h` — 图形库（点/线/矩形/圆/文字）
- `display/lcd.c/h` — ST7789 驱动（含 swap_xy 横屏旋转）
- `display/font5x7.h` — 5×7 字体
- `core/` — 三进制核心（platform-free，源自 chaos_slice）
