cmake_minimum_required(VERSION 3.16)

# chaos-bench
#
# Real-hardware counterpart of the host P1 experiment. Same kernel sources,
# built for esp32s3, to measure what the arithmetic actually costs on the
# chip: RK4 in double vs float, symbol pipeline throughput, and the memory
# ceiling of each entropy estimator.
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(chaos_bench)
