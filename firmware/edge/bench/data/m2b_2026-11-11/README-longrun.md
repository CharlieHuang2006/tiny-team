# 双 ESP32-S3 板上耦合 —— 1 小时长跑数据包

两块 ESP32-S3 通过 UART1 互相交换各自 `L` 流的状态，`R` 流自由演化。
本包是 g=0.50 下的一次长跑记录，以及把"两块板是不是真的同一条流"这件事
变成可复查数字的那几个工具。

> **跨度 59.7 min，但不是连续观测**：主机侧 USB 采集丢了 48.6% 的日志
> （3 个洞，最长 18.1 min），有效采样 222 点。这 222 点 100% 锁定，跨洞读数
> 连续；但没有观测的时间段不能算进"锁定"。详见 `data/summary.txt`。
>
> 丢的原因后来查清了，**不是读缓冲**：录的时候笔记本在用电池，睡着了三次，
> `pmset -g log` 的睡眠/唤醒时刻与三个洞逐秒对得上；主机停读时 ESP32-S3 的
> USB-Serial-JTAG 控制台把日志丢在片上，两块板丢的是同一段。经过见
> `data/summary.txt` 的"空洞是谁的锅"。

## 先看这个

`data/summary.txt` —— 结论、阈值对比、以及三个必须一起引用的注意事项。

## 数据怎么读

`data/trace_A.csv` / `data/trace_B.csv` 是从原始日志里抽出来的样本序列，
只有几千字节，直接可以画图或丢进 pandas：

```
t_s,kind,g,resid,sent,got,rej,gap,ivavg_us,ivslow
```

- `kind=pair` 的行有 `g` 和 `resid`（`resid = |s_self - s_link.peer|`）
- `kind=link` 的行有帧计数和滞后桶
- `t_s` 是**板上 esp_timer**（秒），不是主机墙钟。两块板各自从启动计时，
  所以两边的 `t_s` 可以互相对照（差一个启动偏移），但不要和主机时间混用。

`data/trace_A_56min_withhole.csv` 是更早那次 56 分钟记录，保留它是因为它
里面有排线松脱造成的 33 分钟采集中断，以及**恢复后的第一条读数仍然锁定**——
那是证据，不是一次更差的重复。

## 三件容易看错的事

1. **`age` 不要引用**。它是 reporter 自己采样得到的，被打印停顿污染，
   稳定高估到 30 ms 量级。真实滞后看 `ivavg` / `ivp50` / `ivslow`。
2. **送达率 98.x% 不是链路丢帧**。丢的是 reporter 阻塞引擎时 UART ring
   溢出的帧，每次 seq 跳号丢约 100 帧（≈56 ms 冻结），与 `ivslow` 计数
   一一对应。`tools/long_report.py` 会把这条判定直接打出来。
3. **采集有空洞时不能说"连续 N 分钟锁定"**。空洞来自主机停读（那次是笔记本睡着），
   期间板子照常跑，日志却丢在片上、救不回来。报告会显式打印最长空洞和实际覆盖率；
   `tools/serlog.py` 现在把"主机睡了"和"板子没话"分开记在 `.rec` 旁文件里。

## 复现

```
python3 tools/long_report.py data/long2_A.log data/long2_B.log   # 判定
python3 tools/extract_trace.py data/long2_A.log > out.csv        # 取样
cc -O2 -std=gnu99 -I <chaos_slice>/main -o tbt <chaos_slice>/main/chaos.c \
   tools/test_board_topology.c -lm && ./tbt                      # 拓扑回归 T1-T4
```

`test_board_topology.c` 在主机上复现板上拓扑（互耦合 + 零阶保持 80 步），
把"阈值在 0.10-0.25 之间"这个结论变成会失败的测试，而不是记忆里的说法。
