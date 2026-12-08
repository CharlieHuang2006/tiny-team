# S2-09 上板结果汇总（A、B 两块 S3）

日期 2026-11-29。固件 = S2-07 的 `fa9af4a` + MicroPython v1.29.0 嵌入 + 板上运行器
（提交见固件仓库 `S2-09` 那条）。下面每个数字都指向文件。

## 1. 备份与分区表（第 1 步）

| 板 | 文件 | 字节 | sha256 |
|---|---|---|---|
| A（8 MB） | `~/esp/backup/S2-09/unitA-orig.bin` | 8,388,608 | `29471abe137e221ed4755a49fc88c3333c28d9c47f29a583b79676f340250e43` |
| B（16 MB） | `~/esp/backup/S2-09/unitB-orig.bin` | 16,777,216 | `62c373d9e55ee9ebf3a2b085fafa1a358737b530bd6bdf927fa73c81b820a070` |

两组 sha 也在 `~/esp/backup/S2-09/SHA256SUMS`。从备份 0x8000 解析出的**原分区表**
（A、B 相同，都是 IDF 默认 singleapp）：

```
nvs        type=1 sub=2 off=0x009000 size=0x006000
phy_init   type=1 sub=1 off=0x00f000 size=0x001000
factory    type=0 sub=0 off=0x010000 size=0x100000
```

新表（`partitions-s2-mpy-A/B.csv`）只把 factory 1 MB → 2 MB，偏移一个没变。

## 2. bootloader 不重烧（S2-08 缺口 3）

本板 0x0 处的 bootloader 与本地**任何** build 目录的 `bootloader.bin` 都不逐字节相同
（A：与 `build-t16-edge`、`build-s2-judge-A`、`build-s2-mpy-A` 各差 41 B：镜像头
`spi_size` + 段内几字节 + 尾部镜像 sha）。分区表在 0x8000、app 在 0x10000，与
bootloader 无关，所以两次演练都**只烧 0x8000 + 0x10000**；回滚是整片写回，
bootloader 原样回来。

## 3. 回滚演练（第 2 步）：A、B 各 1 次，2/2 全过

| 项 | A | B |
|---|---|---|
| 烧新表+app | PASS（exit 0） | PASS（exit 0） |
| 新固件启动 banner | PASS `MPYBOOT\|micropython\|heap=262144\|limit_ms=200\|ready=1`（`raw/S2-09/S2-09-drill-A-new-boot.log:112`） | PASS（`S2-09-drill-B-new-boot.log` 同位置） |
| 整片写回 `--after no_reset` | PASS | PASS |
| 启动前读回 sha == 备份 | PASS `29471abe…` | PASS `62c373d9…` |
| 复位后旧固件启动 | PASS | PASS |
| `ASL\|` ready=1 且索引 sha 不变 | PASS `ASL\|A\|1\|50\|6612d42c…` | PASS `ASL\|B\|1\|50\|6612d42c…` |
| 判卷一次 == S2-07 | PASS `PASS` + `06e9d52c…` | PASS 同左 |
| `bb_seq` 继续递增 | PASS 10233 | PASS 10237 |

证据：`S2-09-drill-A.log`、`S2-09-drill-B.log`、`S2-09-drill-*-judge.jsonl`，
原始串口日志 `mini-team/测试/raw/S2-09/S2-09-drill-*-{new,rollback}-boot.log`。

## 4. 单板对照（第 5 步）：A 282/282、B 282/282 逐字节一致

通道：Mac → 中间人控制台（`MTT|A`/`MTT|B` 选目标）→ ESP-NOW → 该板；回包
`MTR/MTB` 由板子广播、中间人原样打印。两块板各自**单独**跑完整题库
（10 题 × 6 用例 + 37 份 bug 写法 = 282 行），每行与 `S2-08-dryrun.jsonl` 比
verdict + got_repr：

| 板 | 行数 | verdict+got_repr 一致 | bug 写法被判 PASS | 无回包 | 板子复位 | 耗时 |
|---|---|---|---|---|---|---|
| A | 282 | **282** | **0** | 0 | 0 | 104.8 s |
| B | 282 | **282** | **0** | 0 | 0 | 104.4 s |

明细：`S2-09-board-A.jsonl`、`S2-09-board-B.jsonl`。

## 5. 沙箱探针（第 6 步）：A 13/13、B 13/13

| 探针 | 期望 | A | B |
|---|---|---|---|
| import 内置模块 | REJECTED | ✓ | ✓ |
| `__import__(...)` | REJECTED | ✓ | ✓ |
| `open(...)` | REJECTED | ✓ | ✓ |
| `getattr(().__class__…)` | REJECTED | ✓ | ✓ |
| float 字面量 | REJECTED | ✓ | ✓ |
| `/` 运算符 | REJECTED | ✓ | ✓ |
| 死循环 | TIMEOUT | ✓ | ✓ |
| 吞 KeyboardInterrupt 的死循环 | 整板复位、Mac 记丢包 | ✓（无 MTR） | ✓ |
| 爆内存 | MEMORY | ✓ | ✓ |
| 深递归 | ERROR | ✓ | ✓ |
| 超长输出 | FAIL + `trunc=1` | ✓ | ✓ |
| 参数注入 payload（手造帧，绕过 task_check） | REJECTED | ✓ | ✓ |
| 复位后自动恢复 | PASS | ✓ | ✓ |

明细：`S2-09-probes-A.jsonl`、`S2-09-probes-B.jsonl`。

## 6. 代价（第 7 步）

| 指标 | A | B |
|---|---|---|
| 单用例往返（Mac→板→Mac，含 2 跳 ESP-NOW）中位 / p95 / max | 115 / 122 / 123 ms | 116 / 122 / 123 ms |
| 板端单用例耗时（MTR 的 `ms`）中位 / p95 | 0 / 200 ms | 0 / 200 ms |
| 源码分片上传 | 题库最大源码 315 B = 4 帧（MTU+3×MTS）；协议 8 帧/s 预算下 ≈0.56 s | 同左 |
| MicroPython 初始化（`mp_embed_init`：gc_init+mp_init） | 4–7 ms（`S1 init`→`S2 payload parse` 日志时间戳） | 同左 |
| 运行器空闲占用 | MP 堆 256 KiB（PSRAM）+ src/pay 缓冲 4 KiB+1 KiB+1（PSRAM）+ 任务栈 48 KiB（PSRAM）+ 队列 24×258 B（内部 RAM） | 同左 |

`ms` 中位 0 是因为题库里绝大多数调用是亚毫秒；p95 200 是 16 条 TIMEOUT 行
（死循环跑满 200 ms 中断）。App 大小：A 951,520 B、B 1,066,960 B（2 MB 分区
余量 55%/49%）。

## 7. 板子最后状态与回滚命令

最后状态：**A、B 都跑新固件**（2 MB 分区表 + S2 固件 + MicroPython + 运行器），
bootloader 未动；中间人跑 `build-s2-mtcoord`（S2-07 协调器 + 三行 MT* 路由），
分区表未动。

回滚（任一块，`--after` 是 esptool 的全局选项，必须写在子命令**前面**）：

```sh
P=~/.espressif/python_env/idf5.3_py3.15_env/bin/python3
$P -m esptool --chip esp32s3 -p /dev/cu.usbmodem-A -b 460800 \
    --after no_reset write_flash 0x0 ~/esp/backup/S2-09/unitA-orig.bin
$P -m esptool --chip esp32s3 -p /dev/cu.usbmodem-A -b 460800 \
    --before no_reset --after no_reset read_flash 0 0x800000 /tmp/verifyA.bin
shasum -a 256 /tmp/verifyA.bin   # == unitA-orig.bin
$P -m esptool --chip esp32s3 -p /dev/cu.usbmodem-A -b 460800 read_mac  # 复位
```

B 换成 `BOARD-B` / `unitB-orig.bin` / `0x1000000`。
中间人回滚：`write_flash 0x10000 build-s2-coord-judge2/ternary_hud.bin`（芯片 esp32）。
