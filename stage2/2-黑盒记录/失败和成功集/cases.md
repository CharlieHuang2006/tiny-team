# 子项目 2 失败和成功集

每案一条：条件、现象、原因、结论。失败案和成功案都记；数字都带 `实操测试数据/` 里的文件:行号。

---

## 案 1（2026-11-11，失败）：B 的 OTG 口当时没有设备，memory 车道空转

- **条件**：unit B（N16R8，MAC `02:00:00:00:00:03`）跑 `CONFIG_BENCH_USBMEM=y` 的 usb 变体，控制台在 UART0。
- **现象**：`usbmem: host up, waiting for a stick on the OTG port` 之后 12 次 `loop N mounted=0 cells=-1`，约 3 s 后 `usb memory: no stick found, memory lane idle`（`edge/bench/data/m2a_2026-11-11/uart.log:83-95`、`:96`）。
- **原因**：那一次 OTG 口上没有任何 MSC 设备（读卡器/盘）应答；不是挂载失败——是**连接事件根本没来**。所以 `mount_stick()` 没被调用，也没有 `vfs_register` 错误码可看。
- **结论**：`mounted=0` 这一行不能区分"卡不在"和"卡在但读不了"。要分开，必须看有没有 `stick connected`（MSC 连接事件）和 `mount failed: vfs=…`（挂载错误）两种不同的行。S2-01 的 probe 就是按这个区分加的（`S2-01-boot-B.log:92` vs `:96`）。

## 案 2（2026-11-29，成功）：64 GB 卡在 B 的 OTG 口，FAT32，4 KB 往返一致

- **条件**：unit B 刷 `build-s2-usbprobe`（`sdkconfig.t16-edge` + `sdkconfig.defaults.usb` + `sdkconfig.defaults.s2probe`：USBMEM=y、S2_PROBE=y、ESP-NOW 保留、控制台仍 UART0），读卡器插 B 的**原生 USB（OTG）口**；B 接 Mac 的是 CH343 USB-UART 桥（`S2-01-usb-tree.txt:259-276`：idVendor 6790/0x1A86、idProduct 21971/0x55D3、Product `USB Single Serial`、Serial `5C94047718`），所以控制台和 OTG 不抢同一个 PHY。
- **现象**：
  - 连接：`usbmem: stick connected (usb addr 1)`（`S2-01-boot-B.log:92`）。
  - 历史：`ledger: 240 records, seq 240, chain 7f5720bc…`、`111 cells, tail run 48 ph 2 T 64 boots 6`（`:93-94`）——卡上原有的 2026-11-11 记忆重新校验通过。
  - 挂载：`mounted /usb: 111 cells remembered`（`:95`）、`fs: rc=ESP_OK total=61895376896 B free=51595935744 B`（`:96`）。
  - 往返：`wrote 4096 B close_rc=0`（`:97`）、`read back 4096 B want_sha=5d9a1bd8… got_sha=5d9a1bd8…`（`:98`）、`RESULT: PASS`（`:99`）。
  - 同固件下 ESP-NOW 仍在：`[ENOW] up: role=child(S3) STA MAC=02:00:00:00:00:03 ch=1/0 peers=1/1 encrypt=1 payload_max=240`（`:145`）；60 s `team_ping` A 13/13、B 13/13（`S2-01-ping.json`，中位 0.03/0.04 s）。
- **原因**：卡是 FAT32（推断依据：`esp_vfs_fat` 只实现 FAT12/16/32，挂载成功且容量 61.9 GB 超过 FAT16 的 2 GB 上限）；读卡器是标准 USB MSC，IDF 的 `usb_host_msc` 不需要额外引脚或驱动。
- **结论**：**B 可以作为黑盒记录的落盘端**：OTG 口、FAT32、61.9 GB 总容量 / 51.6 GB 可用、4 KB 定长往返逐字节一致、哈希链可重放。不格式化的前提下直接沿用卡上已有 111 格历史。下一步（子项目 2 的黑盒日志）可以直接在这个 `build-s2-usbprobe` 上加，把 `EVNT`/新记录类型写进同一条链。

## 案 3（2026-11-29，失败）：两条有依赖的命令放进同一次工具调用，被并发执行

- **条件**：做 S2-02 的变异测试——先把 `bb_verify.py` 的链校验短路（`if False and want != r["rec_hash"]`），跑测试记录变红输出，然后从备份还原。
- **现象**：第一条命令报告 `bb_verify.py:108 if False and ...`（变异已写入）、测试 1 失败（`test_plausible_edit_with_fixed_crc_is_caught_by_the_chain`，`AssertionError: True is not false`）——这两条都对。但第二条命令报 `cp: /tmp/bb_verify.orig: No such file or directory`，**同时**测试输出 `OK`；稍后 `grep -c 'if False'` 又是 1，备份文件其实存在。
- **原因**：`run_commands` 一次调用里的多条命令**并发**执行，不是按顺序。还原命令跑在变异之前，于是"C 备份未建好 → cp 失败"，而它的测试跑在变异写入之前 → 绿；变异随后才落地。
- **结论**：**有依赖的命令必须分开调用**（写、跑、还原各一次调用）。判断"是否还原成功"要看 `grep -c 'if False' bb_verify.py` = 0 + 全绿，不能只看一次 `OK`。串行重做后：变异 = 1 项红（`S2-02-mutation.log`），还原后 = 45 项全绿（`S2-02-unittest.txt`）。

## 案 4（2026-11-29，失败→修正）：自测抓出自己写坏的测试用例

- **条件**：`test_parser_rejects_what_it_should` 最初用 `good.replace(...)` 造畸形帧。
- **现象**：`FrameError not raised : b'BB1|1|2|0|0|0|1|eA==\n'` —— 期望拒收的行其实与合法行逐字节相同，`replace` 的目标串根本没出现（载荷是 `eA==` 不是 `x`）。
- **原因**：用"对合法样例做字符串替换"来造反例，替换没命中时反例悄悄退化成合法样例，测试于是永远绿或者永远红得莫名其妙。
- **结论**：反例要**逐条显式写出**（13 条固定字节串，注释标出各违反哪一条）。这也解释了为什么"测试绿"本身不能当证据：绿得与被测行为无关的测试（教训 L01 的同一类问题）必须先证明它会红。

## 案 5（2026-11-29，成功）：22 组向量 + 45 项测试固定住行为

- **条件**：`code/` 三件（模型、校验、转发）+ `vectors/`(22 组) + `tests/`(45 项)，python3 标准库。
- **现象**：`python3 -m unittest discover -s 'mini-team/Project Stage 2/2-黑盒记录/code/tests' -v` → `Ran 45 tests … OK`（`实操测试数据/S2-02-unittest.txt`）；真实心跳 dry-run 四趟：20+20+285 行 → 314 条消息 / 799 帧，`msg_id` 1..314 连续无重复，第四趟 0 条（`S2-02-forward-demo.log`）。
- **原因**：格式锚点放在 `test_handbuilt.py`（只用 `struct`/`zlib` 照规格重建一条记录），向量只负责冻结行为，两者分工不同，所以向量 sha 由模型一次算出也不算自证。
- **结论**：固件（S2-03）可以拿 `vectors/*.json` 逐字节对照——只要固件对同一组事件产出同样的 sha，就不必再讨论"格式理解是否一致"。


## 案 6（2026-11-29，失败→修正，最重要）：链只绑 CRC32，可被 32 比特凑回

- **条件**：S2-02 初版 `rec_hash = SHA256(prev_hash ‖ le64(seq) ‖ le32(crc))`；记录里 `t_board_ms` 高 4 字节被 CRC 覆盖但没人校验。
- **现象**：Gary 的 `03-工单/S2-02-repro-crc-forge.py` 把第 0 条 payload 的 `verdict=FAIL` 改成 `verdict=PASS`、重算 `sha256(payload)` 字段，再用 GF(2) 消元在 `t_board_ms` 高 4 字节上翻 32 比特，把 CRC 精确凑回原值 → `forged verify ok = True`（我复现：`实操测试数据/S2-02r-red.txt`，`AssertionError: True is not false`）。
- **原因**：CRC32 对 GF(2) 是线性的，32 个自由比特足以指定任意 32 位目标；而链的第三项**就是**这个 CRC，等于链只承诺"CRC 没变"，不承诺"内容没变"。记录里的 `sha256(payload)` 字段虽被 CRC 覆盖，但重算它不需要代价。
- **结论**：链的第三项必须是**内容摘要**：`rec_hash = SHA256(prev ‖ le64(seq) ‖ SHA256(header[0..104) ‖ payload))`；CRC 降级为撕裂/截断检测。已加单测 `tests/test_forge.py`（红→绿见 `S2-02r-red/green.txt`），变异（缩回只含 CRC）26 项红（`S2-02r-mutation.txt`）。教训：**任何"防改"设计都要先问一句：改的人有多少个可调比特，而我的校验只用了几位。**


## 案 7（2026-11-29，失败→修正）：中间人给回执加了 `[mesh] ` 前缀，Mac 一条都认不出

- **条件**：B 写成功后会 `mesh_broadcast("BBA|1001|1\n")`；中间人收到 S3 的回包统一加 `[mesh] ` 前缀打印。
- **现象**：手动抓三端串口能看到 `[mesh] BBA|1001|-1`，但 `bb_send.py` 报 `sent 1 messages, acked 0`；重发被 B 判重复后回 `-1`，看上去像"板子没写"。
- **原因**：Mac 端按行首 `BBA|` 匹配；前缀一加，协议行就退化成人读的日志行。B 其实写成功了（卡上 seq 1 就是那条）。
- **结论**：协议行必须**原样透传**。中间人改为：`BBD|`/`BBA|`/`BBX|`/`BBS|` 直接 `fwrite` 原行，其它照旧加前缀。改后第一发就 `acked 1`。

## 案 8（2026-11-29，失败→修正）：去重键用"比 last_msg 大"，被一个合法大 id 永久顶死

- **条件**：`bb_store_msg_new(id)` 原本是 `id > last_msg`。
- **现象**：向量 19（msg_id = 4294967295）写入后，后面**所有**新消息都被判重复：ack 回 `-1`、卡上不再增长（实测只剩 6 条记录、其中 2 条 boot）。
- **原因**：把"消息序号"当成单调时钟用。一个合法的大 id 会把下界抬到天花板，之后没有更大的 id 可用。规格里只要求"同一条消息重发不写两次"，从没要求 id 单调。
- **结论**：去重改成**最近 16 个 msg_id 的环**（持久化在 sidecar），O(16) 查表，不依赖顺序。改后连续重跑向量，卡上记录数正常累加。

## 案 9（2026-11-29，失败→修正）：dump 走广播，长 dump 必然丢片

- **条件**：`bb_dump` 一次要 332 条记录（约 700 个 `BBD|` 行），每行都是一次 ESP-NOW **广播**、没有 ACK。
- **现象**：全量 dump 后 `bb_verify` 报 `fragment i, expected j`，或直接 `records 0`；同一时刻用 `--from 0 --n 20` 的小窗口却正常。
- **原因**：广播没重传。行数一多，丢一行就断一条记录；`BBX` 结束标记本身也会丢，于是 Mac 只能等超时。
- **结论**：读回改成三段——① 先 `BBQ|0|0` 问 `BBS|next_seq`；② 只 dump 尾部几条；③ 对不完整的 seq 逐条 `BBQ|seq|1` 重取（`bb_run_vectors.dump_exact`）。把"会丢"当已知条件写进协议，而不是假设它不丢。

## 案 10（2026-11-29，失败→修正）：只写不读，把中间人和自己一起堵死

- **条件**：`bb_live` 一次要补发 314 行心跳，fd 是非阻塞的。
- **现象**：`BlockingIOError: [Errno 35]`；改成"等可写再写"后变成 `TimeoutError: serial write stalled for 5 s`，板子那头也不再有输出。
- **原因**：中间人把回执和 dump 打在**同一条串口**上；Mac 只写不读 → 中间人 TX 塞满 → 它阻塞在自己的 printf 里 → 不再读串口 → Mac 的写永远等不到空间。典型的两端互相等。
- **结论**：写等待时必须**顺手读**（`bb_live.Link.write` 在 EAGAIN 分支里 `select` 读口并缓存）。另外每次只发 8 条，避免一次把窗口打满。

## 案 11（2026-11-29，未结）：中间人 02:52 起完全失联，需物理重插

- **条件**：连续跑向量 dump + 启动 30 分钟跟踪（期间有一次两个 `bb_live` 进程同时开同一端口的误操作）。
- **现象**：`/dev/cu.usbserial-COORD` 仍在，但 12 s 抓不到一个字节；`esptool chip-id` 报 `No serial data received`（连 ROM 都不应答）；用 TIOCMBIS/TIOCMBIC 手动拉 RTS/DTR 复位也无效。同一刻 A（`usbmodem-A`）与 B（`usbmodem-B`）都正常（启动日志 128 / 154 行，ENOW 在）。
- **原因**：未定。可能是 CH9102 桥被双进程抢口搞死，也可能板子卡在复位/掉电状态。**没有证据就不断言**。
- **结论**：需要用户把中间人的 USB 拔下再插（或按 RST）。已备份其 app（`~/esp/backup/S2-03/coordinator-app.bin`，sha256 `9f93c52a…`），恢复和续跑的命令都写在 `03-工单/S2-03.md` 回报里。

## 案 12（2026-11-29，成功）：实链向量 21/21、四类篡改全报对、命令样载荷一条没执行

- **条件**：B 跑 `build-s2-bb`、中间人跑 `build-s2-coord`，Mac 经 `/dev/cu.usbserial-COORD`。
- **现象**：① 21 组向量（除 1 组含 boot 事件、只能主机验）逐条比对 `src/kind/t_host/payload` 全一致（`S2-03-vectors.txt`）；② 干净 dump 332 条 `verify OK`，改 1 字节→`tamper seq 166`、删 1 条→`deleted seq 166`、换 2 条→`reordered seq 166`、截尾→`torn_tail seq 330`（`S2-03-tamper.txt`）；③ `team_ping`/`edge_compute`/`coded_op`/超长/非 UTF-8/空载荷 5 条全部原样落盘（seq 327–331 逐字节相同），A 对同一批 BB1 行回 `E_UNKNOWN_TYPE`（拒收，不是执行），中间人只转发（`S2-03-noexec.log`）。
- **原因**：固件只做"收字节、分片、算哈希、写卡"；帧解析严格到 base64 与字段数，payload 从不解析。
- **结论**：黑盒记录在实板上成立：只追加、可验证、不执行。剩下的掉电与长时间跟踪等中间人恢复后补。


## 案 13（2026-11-29，失败→修正）：去重环写两次，复位夹在中间就多写一条

- **条件**：`bb_store_append` 写记录并做一次状态写（seq/head/bytes），回 ack 前再由 `bb_store_msg_done` 写第二次状态（加 msg_id 进环）。
- **现象**：掉电测试出现重复记录，成对出现、相隔 3 条（seq 664 与 667、665 与 668、680 与 683…），每次运行重复 2/6/8/10 条不等；`missing` 始终 0。
- **原因**：复位恰好落在两次状态写之间 → 记录已在卡上、环里没有这个 id → Mac 重发 → 又写一条。第二次状态写是"非原子"的额外一步，只为记一个 id。
- **结论**：msg_id 与记录**同一次**状态写；状态写失败则回滚文件并**不回 ack**。修后 5 次掉电：40/40 回执、丢 0、重 0。

## 案 14（2026-11-29，失败→修正）：`rename()` 在 FatFs 上不可用，存储直接起不来

- **条件**：为修案 13 的原子性，先试"写 `state.tmp` 再 rename 覆盖"。
- **现象**：B 启动日志 `bb: cannot write the state slot`、`bb: store init failed; nothing will be recorded`；整轮掉电测试 0 条记录、0 回执。
- **原因**：这套 VFS/FatFs 没有可用的 rename（目标存在时失败，先 remove 再 rename 仍失败）。原子性不能靠文件系统语义来保证。
- **结论**：双槽 sidecar（state.a / state.b 交替写，开机取 crc 有效且 seq 大的）。任何时刻至少一份完好，不依赖 rename、也不依赖"写一半不会坏"。

## 案 15（2026-11-29，失败→修正）：掉电测试自己的两处假象

- **条件**：第一版 `bb_powercut.py`。
- **现象**：① 只做了 1 次复位（`i < args.cuts` 把调度写死在前 5 行）；② `rst:` 一次都没出现（用 termios RTS/DTR 复位原生 USB 板，控制线没接 EN）；③ 验证报 `deleted seq 0, found 416`（拿切片当整链验，seq 起点没传）。
- **原因**：测试脚本三处把"假设"写成了"事实"：调度公式、复位手段、切片起点。
- **结论**：复位改用 esptool 的 USB-JTAG 序列（每次都有 `rst:`）；`bb_verify` 增 `prev0=None`（切片不要求零 prev）与 `seq0`（切片 seq 起点）。改后 5 次全部 `rst: seen=True`。

## 案 16（2026-11-29，未结）：中间人在高音量灌帧后停止读串口（两次同签名）

- **条件**：`bb_live` 连续补发整份心跳（约 320 条、上千帧）。第一次在 02:52，第二次在 03:52。
- **现象**：中间人仍在打印自己的 tick 日志（4 s 内 258 B），但 Mac 的写操作 30 s 全 EAGAIN；`esptool chip-id` → `No serial data received`；同刻 B 完全正常（`ENOW rx=2323 tx_ok=402`、`cells=191`）。物理拔插后立即恢复。
- **原因**：**未定**。可能的方向（都未有证据）：console 任务卡在 `esp_mesh_send`；stdout 锁被别的任务长期持有；USB-UART 桥的 RX 侧停摆。不写结论。
- **结论（暂时）**：这是真实、可复现的失效，已记入 `框架.md` 修订第 6 条；缓解办法是 Mac 侧限速（每 ≈1 s 一条消息、单条发送、不连发）。需要用户拔插中间人；长期修法要等 S2-05 有稳定的板子后再定位。

## 案 17（2026-11-29，成功）：5 次真复位、0 丢 0 重、链完整

- **条件**：B 跑 `build-s2-bb`（双槽 sidecar + 原子去重）；`bb_powercut.py --cuts 5`，在发送中途用 esptool 真复位 B，随后重发未回执的消息。
- **现象**：5 次复位全部 `rst: seen=True`、`post-reset fragment seen=True`；`chain: records=45 ok=True`；`boot records: 5`；`acknowledged 40/40`；`line records: 40  sent: 40  missing: 0  duplicated: 0`（`实操测试数据/S2-03-powercut.txt`）。
- **原因**：记录先落盘、状态同一次写（含 msg_id）、失败回滚不回 ack；Mac 只重发未回执的，板子按 id 去重。
- **结论**：掉电不丢行、不重行，链在每次重启后继续（`boot` 记录 + 5 条 boot 记录）。这是本子项目最关键的一条证据。



## 案 20（2026-11-29，失败→修）：B 不限速 dump，把中间人的接收队列打爆

- **条件**：S2-03 固件（`build-s2-bb`），`BBQ|4850|8`（8 条记录、26 片）。
- **现象**：26 片只到 21 片；中间人自己的 `[ENOW]` 行 `rxq_full=6`；再大的请求（353 条）几乎全丢。
- **原因**：B 的 `bb_emit()` 直接 `mesh_broadcast()` 连发，射频/发送队列比中间人的"16 深 ESP-NOW 队列 + 115200 控制台（约 60 行/s）"快得多，中间的接收队列溢出丢帧。
- **结论（修法）**：B 侧 dump 节流 `BB_DUMP_FPS = 40`（`bb_emit`，1 ms tick 上 `vTaskDelay(1)` 等下次配额）。**不动**中间人"串口→mesh 8 帧/s"预算。改后同样 8 条记录 26 片全到（0.70 s，`S2-06-cost.txt` 同批探针）。

## 案 21（2026-11-29，失败→修）：BBD 行被别的任务从中间撕开

- **条件**：`build-s2-coord2`，Mac 取一条记录（`BBQ|4850|1`）。
- **现象**：收到 `[RX] bytesE_REJECT|edge|count=8`、`POST| QBfAAOe...`（行首丢失、行尾接到别的行上）——同一条 `BBD` 被切成两段。
- **原因**：中间人 `mesh_rx_task` 先 `fwrite(正文)` 再 `fputc('\n')`，两次写之间别的任务（`E_REJECT`、`[ENOW]`、`REC`）也在同一个 stdout 上打印；newlib 的缓冲还会在半行处 flush。
- **结论（修法）**：`con_line()` 一次 `fwrite(正文+'\n')` + 一把互斥锁；`setvbuf(stdout, _IOLBF)`；`esp_log_set_vprintf` 让 `ESP_LOG` 走同一把锁。改后同样请求 26/26 片、0 行畸形。

## 案 22（2026-11-29，失败→修）：`realloc` 第一次调用没分配就返回成功 → StoreProhibited 重启

- **条件**：第一版偏移索引，`idx_reserve(1)`（`s_idx == NULL, s_idx_cap == 0`）。
- **现象**：一收到 `BBQ|4857|1`，B 立刻 `Guru Meditation Error: Core 0 panic'ed (StoreProhibited)` 并重启；之后所有 dump 请求石沉大海、`next seq` 每次多 1（多一条 boot 记录），而 `team_ping` 仍正常（bb 任务单挂在 `bb_task`）。
- **原因**：`uint32_t cap = s_idx_cap ? s_idx_cap : 512; if (cap >= need) return 0;` —— 空指针也满足"512 够用"，于是返回成功但没分配，调用方写 `s_idx[0]`。
- **结论（修法）**：判据改成"分配过 **且** 够用"：`if (s_idx != NULL && s_idx_cap >= need) return 0;`。**教训**：容量判断必须包含"已经分配"这一项，否则 0 容量会被当成无穷大。

## 案 23（2026-11-29，失败→修）：每条 `fseek` 建索引，100 s 建不完

- **条件**：第二版索引，逐条 `fseek(off) + fread(140)`。
- **现象**：`BBQ|0|1` 100 s 没有一片回来；板子没重启、状态查询 `BBQ|0|0` 0.03 s 就回。
- **原因**：这套 USB-FAT 上"每条一个 fseek"远比顺序读贵（顺序走完 1.1 MB 是 6.7 s，逐条 seek 100 s 没走完），而索引没建好就不发第一片。
- **结论（修法）**：顺序一遍（读头 + 读 payload 只为前进），禁止逐条 seek；再加 `s_idx_tried`：一次建不好，不要在随后的每个请求里重试一整遍。实测 4,876 条 **6.7 s** 建好。

## 案 24（2026-11-29，失败→修）：CRLF + 严格 base64 → 全卡回读 0/4,876

- **条件**：`bb_fetch.Assembler` 用 `base64.b64decode(..., validate=True)`；中间人控制台是文本模式，`BBD` 行到 Mac 是 `...==\r\n`。
- **现象**：全卡 dump 跑完每个 100 条区间都是 `0/100`、`first pass 100 holes`，板子和链路都正常（同样的请求手工发能收到 100 行）。
- **原因**：`validate=True` 把行尾 `\r` 当非法字符，`feed()` 一条也没收下；旧的 S2-03 工具用 `validate=False`（会静默丢掉非法字符）才没暴露。
- **结论（修法）**：解析层先 `rstrip('\r\n')` 再严格解码；回归测试 `test_crlf_lines_are_accepted`（先红后绿）。**教训**：严格模式遇到"上游默认带 CRLF"会全盘拒绝，比宽松模式更难看出原因。

## 案 25（2026-11-29，成功）：全卡 4,876 条一次读齐、0 洞、0 缺，290.5 s

- **条件**：`build-s2-bb`（40 帧/s 节流 + 偏移索引）+ `build-s2-coord3`（一行一次写）；`bb_dump.py --from 0 --all --chunk 100`。
- **现象**：**4,876/4,876 条、1,143,770 B、49 次请求、首轮 0 洞、repaired 0、missing 0、16.8 条/s**；`bb_verify` 判 `OK`，链头 `4ccc4bf1…`（`S2-06-card-full.txt`、`S2-06-card-verify.txt`）。
- **原因**：节流把丢帧从源头去掉；索引把"按 seq 补一条"从 6.82 s 压到 0.09 s，补洞即使发生也便宜；客户端每条独立验，读不齐就点名。
- **结论**：S2-03 里"353 条只核到尾部 10 条"的限制解除；读回现在是"齐或点名"，不是"尽量"。


## 案 18（2026-11-29，成功）：灌帧 10 分钟，中间人不再挂死

- **条件**：`build-s2-coord2`（串口→mesh 8 帧/s 预算、`E_BUSY` 明确拒收、回声抑噪）；`bb_flood.py --seconds 600 --rate 60`。
- **现象**：注入 **35,991 帧**；`E_BUSY` 1,166 行、`E_REJECT` 1,111 行（都是汇总行，不是逐条）；灌完再发一条普通消息 **ack 收到**，尾部 dump **验链通过**（`S2-03-flood.txt`）。
- **原因**：过载被"明确丢弃 + 由 Mac 重发"吸收，读串口那条任务从不阻塞。
- **结论**：02:52 / 03:52 的"停止读串口"在这套负载下不再出现；根因仍未定（案 16），但失效模式被挡住了。

## 案 19（2026-11-29，成功 + 一条限制）：30 分钟真实心跳 341/341

- **条件**：`bb_live.py`，每轮 1 条、约 0.9 s 一轮，累积 ack；从整份心跳补发开始，随后追新增行 30 分钟。
- **现象**：**341 条发出、341 全 ack、重发 0、pending 0**（`{"sent":341,"acked":341,"resends":0,"pending":0}`）；结束后尾部 10 条回读——链 `ok=True`、10 条记录 10 个不同 payload、`duplicates 0`（`S2-03-live-tail.txt`）。
- **限制**：整窗口（353 条 ≈ 1000 行）回读在广播通道上丢片严重，逐条重取要十几分钟仍不全；因此只核尾部 10 条（另加本单早前 332 条整卡 dump）。**这是读回通道的限制，不是卡上数据的缺口**：卡上 `next seq 4858` 与 341 条 ack 对得上，`bb.bin` 1,141,250 B。
- **结论**：记录侧成立（不丢不重、可验链）；读回侧的吞吐是下一步要改的地方（B 端 dump 加节流，或改成分段确认）。

## 案 26（2026-11-29，失败→修）：同一个 msg_id 换了内容，B 只回执不写 —— “回执了但没写”

- **条件**：S2-10 双跑里发 15 条心跳（`--heartbeat-every 3`），Mac 每轮从 1 重新数 msg_id。
- **现象**：15 条全收到 `BBA` 回执，卡上只有 6 条（cases 失败 29）。手查：B 的心跳去重只看 `msg_id`（`bb_store_msg_new()`），同一个 id 再来一次就回执“上次那条记录的 seq”，**根本不去组装、也不看内容**。
- **原因**：身份和内容混在一个键上。`msg_id` 只说明“这是哪个消息”，不说明“这条内容写过没有”；把回执当成写入证明，缺的就是内容这一半。
- **修法（选 B：回 `E_DUP_CONFLICT`、不回执、不写）**：帧入口不再按 id 丢弃，一律交给组装器；组装完在 `bb_sink()` 里按 `bb_msg_rule(seen, prev_digest, new_digest)` 决定：没写过 → 写 + `BBA`；同 id 同内容 → `BBA` 上次的 seq（真重发）；同 id 不同内容 → **不写**、回 `E_DUP_CONFLICT|<id>|<digest8>`，Mac 记“未写”。理由：① 一条记录一个 id，写两条同 id 会让“按 id 回读”有歧义；② Mac 的 id 源已经持久化（`bb_live` 的 state 文件），id 复用是 bug，必须看得见而不是被链悄悄吸收；③ “回执 = 已写入”继续成立——冲突有自己的行，不借回执说话。内存里每个 id 记一份 payload 的 FNV-1a（`bb_store_msg_digest()`），重启后 digest 未知（状态槽没有位置）→ 按老规则当重发，S2-03 的“重启后重发不写第二份”不受影响。
- **还踩了一层**：`E_DUP_CONFLICT` 从 B 发出来了，Mac 却一条都收不到——中间人只透传 `BBD/BBA/BBX/BBS`（`coordinator/firmware/main/main.c:534`）。加上前缀后 15/15 到达。**跨组件的新协议行，要同时改“谁发”和“谁转发”。**
- **证据**：`S2-11-conflict.jsonl`（第 16 行往后：round 2 全 conflict；末行 summary：receipts 15、conflicts 15、card 15、`receipts_equal_records: true`、`missing 0`）；宿主测试 `tools/test_bb_rec.c` 的 `-- msg id rule (S2-11) --` 5 条；变异（把规则改回 `BB_MSG_DUP`）→ `FAIL same id, other content is a conflict`。


## 案 33（2026-11-30，失败→定位→改法）：整卡 dump 跑到 13k 条后连续 0/100 —— 不是挂死，是请求排队

- **条件**：S2-25 收工回归，`bb_dump.py --all --chunk 100 --tries 8`，卡上 15,546 条（`S2-25-fullcard.dump`），中间人 `build-s2-coord-mpy`、B `build-s2-s220-B`，运行中没烧写、没复位。
- **现象**：00:56–01:40 跑了 2,400 s、读到 13,200 条（约 5.5 条/s），随后 **`seq 14100..14699` 连续 6 块全是 `0/100, first pass 100 holes, repaired 0, requests 29`**，每块耗时 29 s，进程还活着但一条也读不回来。
- **诊断（先证明协调者没死）**：① 客户端被 kill 后，另起一个探针打开同一个口，第一条就读到 `[RX] bytes=543418 pend=0 pend_max=70 up=4396s` —— 字节在涨、`pend` 是 0（不是固件不读）、`up=4396 s` 说明它**这 73 分钟没有重启**；② 单条读 `BBQ|15540|1` → `BBD|15540|0|2|…` + `BBD|15540|1|2|…` + `BBX|15540|1`，好；③ 一次性重读失败窗口 `--from 14200 --n 100 --chunk 100` → **100/100，首轮只 1 个洞，5.3 s，18.7 条/s**；④ 打开端口时先读到 **`BBX|14732|32`** 的残留回包——协调者还在为很久以前的请求发数据。
- **原因**：dump 客户端发下一块请求比协调者把上一块排完快。100 条记录约 200 个 BBD 分片，按中间人 8 帧/s 的转发预算要 25 s，而 `bb_fetch` 的 `IDLE_S=1.0` 一到就把这一块判成"全洞"、继续发下一块；请求越积越多，每一块的应答都晚于自己的窗口 → 后面的块全空。**不是挂死签名**（`bytes` 在涨、`pend` 不堆），也不该按 hang 记录。
- **改法**：分段跑，每段一个新进程（0/4000/8000/12000），段与段之间留排空时间；每段用 `BBD|` 的 seq 集合自己数条数，短了重试一次，最后 `cat` 合并再 `bb_verify`。这样单段积压不会跨段传染，坏一段也只丢 4000 条而不是整份。
- **结论**：读回通道的"块大小 × 转发预算"是硬约束：**100 条/块的请求窗口必须 ≥ 25 s，或者块要更小**。下次要么 `--chunk 20`，要么给 `bb_fetch` 加"上一块没排完不发下一块"（本轮没改共享工具，只在 S2-25 用分段绕过）。
