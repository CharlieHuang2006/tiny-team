# mesh + harness 骨架（2026-11-27）

mini-team 的「无线组网 + harness」骨架数据。rule 见
`~/learning-loop/mini-team/rule.md`（实际在 `~/.cline/data/workspaces/chat/learning-loop/mini-team/rule.md`）。

## 三块板子 + 角色

| 板子 | 串口 | 角色 | mesh 角色 |
|---|---|---|---|
| 经典 ESP32 | `/dev/cu.usbserial-COORD` | 中间人 coordinator | **root** |
| S3 N8R8 | `/dev/cu.usbmodem-A` | edge-coding | child |
| S3 N16R8 | `/dev/cu.usbmodem-B` | edge-debugging + advice | child |

## 组网（mesh）

- `mesh.c/h`：ESP-MESH 骨架（自组网，无路由器，root 自己开 AP）
- mesh ID = `"TMNTEA"`（6 字节，三块板子相同才能组网）
- root（中间人）`esp_mesh_fix_root(true)` + `esp_mesh_set_type(MESH_ROOT)`
- 通信：`mesh_broadcast()` 广播 JSON

### ⚠️ 无路由器 root 的关键坑（已踩通）

ESP-MESH 的 `esp_mesh_set_config` **强制要求 `router.ssid_len >= 1` 且 `router.password >= 8` 字符**。
直接给 `ssid_len=0`（想表达"无路由器"）会返回 `ESP_ERR_MESH_ARGUMENT`，mesh 根本起不来。

**正确做法**：给一个不存在的假 SSID（如 `"NONE"`），root 会尝试连接失败（连不上），但仍作为
root 开 AP 让 child 连接。详细调试过程见 `mesh-root-debug.md`。

## harness（任务/结果 JSON schema）

- 由终端分身设计，见 `JSON_SCHEMA.md`（后台生成中）
- 参照 Claude Code subagent harness + 电脑 multiagent 信箱格式

## 双核分工（每块板子）

- 核 A = AI（TinyML / JSON AI）
- 核 B = 已有核心 / 子程序（三进制 Lorenz 核心、net watcher）

## 状态

- [x] rule.md 写入 learning-loop（含双核分工）
- [x] mesh.c/h 组网骨架
- [x] JSON_SCHEMA.md（分身设计，20 项校验全 PASS）
- [x] 中间人（经典 ESP32）mesh root 建立成功（is_root=1 layer=1）
- [x] 两块 S3 烧写 mesh child 固件（`build-mesh` / `build-mesh-n16`，COUPLE+MESH 变体）
- [x] 三块板子 ESP-MESH 组网完成（root ← S3 A layer2 ← S3 B layer3）
- [x] 端到端跑通：child 上报 TinyML result JSON，root 接收打印 `[mesh] {...}`

## 组网实测结果（2026-11-27）

```
root(中间人)  layer 1  ← child connected: 02:00:00:00:00:02 (S3 A) + 02:00:00:00:00:03 (S3 B)
S3 A(N8R8)    edge-coding
S3 B(N16R8)   edge-debugging
```

### harness 端到端闭环（实测通过）

电脑串口发 task → 中间人 `[route]` 路由表单播 → S3 执行 → `[mesh]` result 回传：

```
> {"v":1,"kind":"task","task_type":"team_ping","from":"atlas","to":"coordinator"}
[route] task -> mesh broadcast: {"kind":"task","task_type":"team_ping",...}
[mesh] {"kind":"result","status":"ok","task_type":"team_ping","from":"edge-coding","unit":"A"}
[mesh] {"kind":"result","status":"ok","task_type":"team_ping","from":"edge-debugging","unit":"B"}

> {"v":1,"kind":"task","task_type":"edge_compute","from":"atlas","to":"coordinator"}
[mesh] {"kind":"result","status":"ok","task_type":"edge_compute","from":"edge-coding","unit":"A","ml":0.430,"H1":0.964,"dH":0.000}
[mesh] {"kind":"result","status":"ok","task_type":"edge_compute","from":"edge-debugging","unit":"B","ml":0.705,"H1":2.527,"dH":0.002}
```

- Lorenz 核心保留（L ~181k steps/s、R ~487k steps/s，双板 UART 耦合 resid ~1e-5）
- TinyML 在线训练（收到 edge_compute task 才回 result）
- 双核分工：L/R 引擎占 core0/1（优先级 6，从不 yield），TinyML+mesh 跑在 reporter 循环（优先级 7，每秒一次）

### MVP harness 的 task_type（S3 用 strstr 匹配，无 cJSON）

| task_type | S3 动作 | result |
|---|---|---|
| `team_ping` | 心跳 | `status:ok, unit` |
| `edge_compute` | 跑一次 TinyML 推理 | `ml, H1, dH` |
| `query` | 报告 Lorenz 吞吐 | `L_steps, R_steps` |
| 其他 | 拒绝（P2） | `status:rejected, E_UNKNOWN_TYPE` |

## 关键实现细节

- S3 mesh child：`bench/main/mesh.c`（复用中间人的，`mesh_init(false)` child 模式，channel=0 自动扫描找 root）
- S3 TinyML：`bench/main/tinyml.c`（4 参数感知器，特征 = H1/dH/LZ 率）
- 构建变体：`sdkconfig.defaults.mesh`（COUPLE+MESH），`build-mesh`（8MB）/ `build-mesh-n16`（16MB）
- 无路由器 root 的关键坑见 `mesh-root-debug.md`（成功/失败对照）
- 两个编译坑（已踩通）：① reqs 要无条件声明（依赖图先于 sdkconfig 生成）② 函数名不能叫 `mesh_recv`（和 libmesh.a 冲突，改 `mesh_poll_rx`）

## 两块 S3 板子现状（已确认，未改动）

- S3 A（`BOARD-A`，MAC `02:00:00:00:00:02`）：**N8R8**（edge-coding），跑 bench 固件 unit A
- S3 B（`BOARD-B`，MAC `02:00:00:00:00:03`）：**N16R8**（edge-debugging，插着 USB/SD 卡 = memory）
- 源码：`~/esp/chaos_slice/bench/`（ESP32-S3 目标，`bench_main.c` 1243 行）
- 双核已被占用：engine L 在 core0、engine R 在 core1（`xTaskCreatePinnedToCore`，忙循环从不 yield）
- 双板通过 UART1 耦合（`couple_link.c`），net watcher（`watch_esp.c`）观察轨迹
- 主循环（app_main，优先级 7）每秒 `vTaskDelay(1000ms)` 打印状态 → **这是 mesh + TinyML 的插入点**（不动 engine_task）
