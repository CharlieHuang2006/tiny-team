cmake_minimum_required(VERSION 3.16)

# 三进制 Lorenz 混沌计算单元（经典 ESP32 + ST7789 彩色屏）
set(COMPONENTS main)
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(ternary_hud)
