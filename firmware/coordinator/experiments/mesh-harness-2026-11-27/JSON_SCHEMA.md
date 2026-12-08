# mini-team JSON Schema v1

> 3 块 ESP32 组成的**硬件 mini-team**的任务协议。电脑 agent-team 把「繁杂但简单的边缘 code 任务」派下来，
> 中间人路由到两块 S3，执行结果原路回传。
>
> - 依据：`learning-loop/mini-team/rule.md`（构造、角色、记忆、派任务方式）、`01-基础要求/基础要求.md`
>   （信箱、`ball`、防静默、学习标签三行）、`05-学习和讨论结论/教训.md`（L02/L11/L12/L14 直接落进协议）。
> - 参照：Claude Code 的 subagent harness（角色固定、输入输出约定、父级只收结构化结果）、
>   电脑 multiagent 的信箱格式（发件人 / 收件人 / `ball` / EOF）。
> - 现状：中间人已有 `ai_console_task` + `json_ai`（cJSON，一行一问一答，`line[256]`）。
>   本文按「一块 MCU 用 cJSON 真能解析」来定尺寸，不按电脑的宽裕内存定。
>
> 版本：`v = 1`（2026-11-27）。字段只增不改；删字段或改语义必须 `v = 2`。

---

## 0. 五条设计原则（协议层的硬约束）

| # | 原则 | 具体表现 | 来自 |
|---|---|---|---|
| P1 | **一条消息一行，一行一个 JSON** | 串口按 `\n` 切帧；没有 `\n` 就不算完整消息；`}` 不是结束标志 | 现有 `ai_console_task` 就是按行读 |
| P2 | **未知不是默认值** | 不认识的 `task_type`、`kind`、`verdict`、缺必填字段 → **明确拒绝并回错误码**，不猜、不落默认执行 | L02 |
| P3 | **每跳都有球，且只有一个** | 每条消息带 `handoff.ball`，恰好一个 actor；谁手上没球就不能动 | L11、基础要求§六 |
| P4 | **id 用字符串，不用序号当主键** | `task_id` / `msg_id` / `case_id` 自带时间 + 随机后缀，文件名直接用 id | L14 |
| P5 | **超时、离线、拒绝都要说话** | 三种情况都必须产出 `result(status=...)` + `feedback`，不允许静默丢弃 | L11、防静默 |

---

## 1. 节点、actor 命名

`from` / `to` / `cc` / `origin` / `handoff.ball` / `actor` 全部只允许下面这张表里的值。

| actor | 是什么 | 板子 | 信箱发件名 | 能收的 `kind` |
|---|---|---|---|---|
| `user` | 用户（只作持球人，不直接收发 JSON） | — | `user` | 只出现在 `ball` |
| `claude` | VS Code 里的 Claude Code | — | `claude` | `result` `feedback` `log` |
| `atlas` | 底层框架 agent（ATLAS） | — | `atlas` | `result` `feedback` `ack` |
| `deepseek` | 上层建筑 agent | — | `deepseek` | `result` `feedback` `ack` |
| `argus` | 审查 / 看门 | — | `argus` | `log` `feedback`（只读抄送） |
| `coordinator` | 中间人（经典 ESP32 T-Display） | esp32-classic | — | 全部 |
| `edge-coding` | 产出边缘代码 | ESP32-S3 **N8R8** | — | `task` `ack` `result` `feedback` `log` |
| `edge-debugging` | 审查代码 + 给建议 | ESP32-S3 **N16R8** | — | `task` `ack` `result` `feedback` `log` |
| `net-watcher` | 电脑侧网络 / code 安全监视 | — | — | `log`（只读抄送） |

规则：

1. `from` = **这一跳的发件人**，中间人转发时改写成 `coordinator`。
2. `origin` = **最初发起人**，任何一跳都不改写。日志、学习记录、`ball` 归属都看 `origin`。
3. 电脑侧 agent 之间互相派任务不走这套协议（那是信箱的事）；这套协议只负责 **电脑 ↔ 中间人 ↔ S3**。
4. `cc` 默认 `["argus"]`：运转日志抄送 ARGUS 这一层，对应「三方来信最终汇集到 ARGUS」。

---

## 2. 传输与分帧

### 2.1 电脑 ↔ 中间人：串口 NDJSON

- 物理：USB 串口，115200 8N1，**只走文本**，不打包二进制。
- 帧：`\n` 结尾的一行 UTF-8 JSON。行内不允许裸 `\n`（字符串里的换行必须写 `\n`）。
- 这是「EOF」在硬件上的等价物：**看见 `\n` = 这一封信写完了**。
- 单行上限 **4096 字节**（含 `\n`）。超了 → 中间人回 `ack(status=rejected, error.code=E_TOO_BIG)`，并把该行剩余字节读空丢弃，避免半行污染下一帧。
- 中间人现有 `line[256]` 只够 `json_ai_ask` 的小问题；接任务时按 **4096 静态缓冲 + cJSON** 改，一次只解析一条。

### 2.2 中间人 ↔ S3：ESP-MESH（ESP-NOW 承载）

- ESP-NOW 单包有效载荷上限 1476 B。留出头部余量，**单帧 data 上限 1024 B**。
- 整条消息上限 **16384 B**；超过就回 `E_TOO_BIG`，让电脑改走 `artifact_ref`（SD 卡取文件）。
- 大于 1024 B 的消息由**传输层**切片，协议层不感知内容：

```json
{"v":1,"kind":"frag","frag_id":"f_20261127T061502Z_9c1e","i":1,"n":3,"eof":false,"data":"{\"v\":1,\"kind\":\"task\",\"task_id\":\"t_2026..."}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `frag_id` | string | 是 | 同一条消息的所有片共用 |
| `i` | int | 是 | 片序号，从 0 起 |
| `n` | int | 是 | 总片数，≥1 |
| `eof` | bool | 是 | `i == n-1` 时为 `true`，等价信箱的 EOF |
| `data` | string | 是 | 该片的原始字节（UTF-8 文本片段，片内不再 base64） |
| `sha256` | string | 否 | **整条**消息重组后的 sha256，只挂在 `eof=true` 那片；缺省则不校验，校验不过回 `E_ARTIFACT_HASH` |

重组规则：缺片超时 **5 s** 丢弃整条并回 `feedback(verdict=fail, error.code=E_FRAG_TIMEOUT)`；`n` 与实际收到的片数不符同样丢弃。**不拼半条去执行**。

`frag` 是**传输层帧，不是信封消息**：它没有 `from` / `to` / `handoff.ball`，重组完成后才得到一条完整信封。别把 `frag` 当成 `kind` 去校验 actor 字段。

### 2.3 尺寸预算（设计值，不是实测值）

| 项 | 预算 | 说明 |
|---|---|---|
| 串口单行 | 4096 B | 中间人静态缓冲 |
| MESH 单帧 | 1024 B | ESP-NOW 1476 减头部 |
| 单条消息 | 16384 B | 超出走 SD |
| `artifacts[].content` 内联 | 3072 B | 超出写 `path` |
| 单条日志 | 1024 B | 轮转文件，不追加大 JSON |
| 任务队列深度 | 16 | 满了回 `E_BUSY`，不丢 |

### 2.4 ack（可选的收条）

只在**串口**和**跨板派发**用，用来把「收到没有」和「执行完没有」分开。`ack` 不替代 `result`。

```json
{
  "v": 1, "kind": "ack", "msg_id": "m_20261127T061500Z_a4d2", "seq": 43,
  "ts": "2026-11-27T06:15:00.180Z", "from": "coordinator", "origin": "atlas",
  "to": "atlas", "cc": ["argus"], "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061500Z_7f3a", "hop": 1,
  "handoff": { "ball": "edge-coding" }, "body_key": "ack",
  "status": "accepted",
  "accepted_task_id": "t_20261127T061500Z_7f3a",
  "queue_depth": 1,
  "error": null
}
```

`status`：`accepted` / `duplicate` / `rejected` / `busy`。`rejected` 与 `busy` 必带 `error`。

---

## 3. 通用信封（envelope）

**`task` / `result` / `feedback` / `ack` 共用这 15 个字段**。MCU 侧先校验信封，再按 `kind` 分派到各自的解析函数。两个例外：`log` 用 `log_id` 代替 `msg_id`（§7.1），`frag` 是传输层帧、没有信封（§2.2）。

```json
{
  "v": 1,
  "kind": "task",
  "msg_id": "m_20261127T061459Z_0a11",
  "seq": 41,
  "ts": "2026-11-27T06:14:59.880Z",
  "from": "atlas",
  "origin": "atlas",
  "to": "coordinator",
  "cc": ["argus"],
  "trace_id": "tr_20261127T061459Z_0a11",
  "reply_to": null,
  "hop": 0,
  "handoff": { "ball": "coordinator" },
  "transport": { "link": "serial", "rssi": null },
  "body_key": "task"
}
```

（这是**只有信封**的样本，不是完整任务；完整任务见 §4.1。`kind` 写 `task` 只为让校验顺序能走通。）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `v` | int | 是 | 协议版本，本期必须 `1`；不认识回 `ack(rejected, E_BAD_VERSION)` |
| `kind` | enum | 是 | `task` / `result` / `feedback` / `log` / `ack` / `frag` |
| `msg_id` | string | 是* | `m_<UTC 到秒>_<4 hex>`；全局唯一；**日志文件名直接用它**（P4）。*`log` 例外：用 `log_id` 作身份（§7.1） |
| `seq` | int | 是 | 该节点出站单调递增序号；排序、发现丢包用 |
| `ts` | string | 是 | ISO-8601 UTC，毫秒。**只作显示**；跨板比较时间一律用 `ttl_ms`（板子没有 RTC） |
| `from` | enum actor | 是 | 本跳发件人 |
| `origin` | enum actor | 是 | 最初发起人，不改写 |
| `to` | enum actor | 是 | 本跳收件人 |
| `cc` | array\<actor\> | 否 | 默认 `["argus"]`；只读抄送，不回 `ack` |
| `trace_id` | string | 是 | 一条任务链（含审查回环）共用；`task_id` 之外的第二把钥匙 |
| `reply_to` | string \| null | 是 | 上一跳 `msg_id`；首跳为 `null` |
| `hop` | int | 是 | 从 0 起，每转发 +1；`> 8` 丢弃并记 `run_log(event=drop)`，防环 |
| `handoff` | object | 是 | `{"ball": actor}`，**恰好一个**：收到这条消息后，下一个必须动的节点。见 §8.2 |
| `transport` | object | 否 | `{"link":"serial"\|"mesh","rssi":int\|null}`，链路诊断用 |
| `body_key` | string | 是 | 与 `kind` 相同。给 cJSON 一个廉价一致性检查：`body_key != kind` 即拒 |

**为什么不把 `task` 埋在 `body` 里**：MCU 上每多一层嵌套就多一次 `cJSON_GetObjectItem` 和一份指针表。信封字段平铺，只有 `payload` / `artifacts` / `feedback` 这类天然是对象的东西才嵌套。

### 3.1 信封校验顺序（每块板子都一样）

1. 行长度 ≤ 4096（串口）或分片重组完成 → 否则 `E_TOO_BIG` / `E_FRAG_TIMEOUT`。
2. `cJSON_Parse` 成功 → 否则 `E_BAD_JSON`（现有 `json_ai_ask` 就返回 `{"error":"bad json"}`，扩成带 `error.code`）。
3. `v == 1` → 否则 `E_BAD_VERSION`。
4. `body_key == kind`，`kind` 在枚举内 → 否则 `E_BAD_KIND`。
5. `to` 是自己 → 否则丢弃（不是给你的，不回话）。
6. `hop <= 8`、`ttl_ms > 0`；`task` 另需 `guard.token` 匹配 → 否则 `E_HOP_LIMIT` / `E_DEADLINE` / `E_AUTH`。
7. 按 `kind` 走 `parse_task` / `parse_result` / `parse_feedback` / `parse_log`。

任何一步失败：**记一条 `run_log(event=drop, detail.error=...)`，再回一条 `feedback`**。只有 `E_AUTH` 例外——不回内容，只记日志（不回话给未认证来源）。

---

## 4. task 格式（电脑 → 中间人 → S3）

电脑侧由 **ATLAS / DeepSeek** 发起（底层派单），`from` 写实际发起的 agent，`to` 写 `coordinator`。

### 4.1 例子（电脑首跳，`route_target=auto`）

```json
{
  "v": 1,
  "kind": "task",
  "msg_id": "m_20261127T061500Z_7f3a",
  "seq": 42,
  "ts": "2026-11-27T06:15:00.120Z",
  "from": "atlas",
  "origin": "atlas",
  "to": "coordinator",
  "cc": ["argus"],
  "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": null,
  "hop": 0,
  "handoff": { "ball": "coordinator" },
  "transport": { "link": "serial", "rssi": null },
  "body_key": "task",
  "task_id": "t_20261127T061500Z_7f3a",
  "task_type": "edge_coding",
  "priority": "P1",
  "deadline": "2026-11-27T06:16:30.000Z",
  "ttl_ms": 90000,
  "route_target": "auto",
  "attempt": 0,
  "max_attempts": 1,
  "idempotent": true,
  "payload": {
    "template": "ternary_lorenz_stepper",
    "language": "c",
    "api": "void lorenz_step(float *x, float *y, float *z, float dt)",
    "params": {
      "sigma": 10.0,
      "rho": 28.0,
      "beta": 2.6667,
      "dt": 0.01,
      "fixed_point": "q16.16"
    },
    "accept": ["standalone_compiles", "same_input_same_output", "no_malloc", "no_float_trig"]
  },
  "constraints": {
    "max_bytes": 2048,
    "max_runtime_ms": 3000,
    "allow_network": false,
    "allow_fs": false,
    "language_std": "c99"
  },
  "guard": {
    "token": "sha256:5f1c0b7e",
    "sandbox": "static-only",
    "net_watcher": "observe"
  },
  "review": { "by": "edge-debugging", "blocking": true }
}
```

中间人收到后不改 `task_id` / `trace_id` / `payload`，只改：`from → coordinator`、`to → 目标 S3`、`hop + 1`、`reply_to → 本条 msg_id`、`msg_id → 新 id`、`handoff.ball → 目标 S3`、`route_target → 实际目标`、`ttl_ms → 剩余值`。这叫**路由改写**，规则见 §8。

### 4.2 字段说明

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `task_id` | string | 是 | `t_<UTC>_<4 hex>`。**幂等键**：同 `task_id` 在 600 s 内重复到达，中间人返回缓存结果并标 `duplicate:true`，不重跑 |
| `task_type` | enum | 是 | `edge_coding` / `edge_review` / `edge_advice` / `edge_fix` / `edge_compute` / `edge_smoke` / `team_ping` / `cancel` / `query`。未知值 → `E_UNKNOWN_TYPE`（P2） |
| `priority` | enum | 是 | `P0`（立刻，最多 1 个在飞）/ `P1` / `P2`（默认）/ `P3`（空闲时做） |
| `deadline` | string \| null | 否 | 绝对时间，**只给人看**；板子不信任自己的时钟 |
| `ttl_ms` | int | 是 | 相对有效期，由**收到消息的那一跳**起算。S3 只认这个。缺省 60000 |
| `route_target` | enum | 是 | `auto` / `edge-coding` / `edge-debugging` / `broadcast`。显式值与 `task_type` 冲突 → `E_ROUTE_CONFLICT`，**不静默改道** |
| `attempt` | int | 是 | 第几次尝试，从 0 起；中间人重派时 +1 |
| `max_attempts` | int | 是 | 默认 1。只对 `E_INTERNAL` / 传输失败重试；`E_UNSAFE_CODE`、`E_CAP_MISSING` 不重试 |
| `idempotent` | bool | 是 | `true` 表示重放安全；`false` 只允许 `attempt=0` |
| `payload` | object | 是 | 按 `task_type` 取一种形状，见 §4.3。解析失败 → `E_BAD_PAYLOAD` |
| `constraints` | object | 否 | `max_bytes` / `max_runtime_ms` / `allow_network` / `allow_fs` / `language_std` / `max_flash_bytes` |
| `guard` | object | 是 | 安全信封：`token`（共享密钥哈希）、`sandbox`、`net_watcher`。`token` 不匹配 → `E_AUTH`，任务不落地 |
| `review` | object | 否 | `{"by":"edge-debugging","blocking":true}`：代码产出后自动追加一跳审查；`blocking` 决定回传电脑前是否等审查 |

三个**不建议**的写法（会破坏路由的确定性）：

- 用 `handoff_note` / 自然语言说明「这个请给审查板」——**路由只看 `task_type` + `route_target` + 能力表**（L12）。
- 用 `deadline` 让 S3 自己判断超时——S3 没有 RTC，只认 `ttl_ms`。
- 用自增序号当 `task_id`——换一块板、重启一次就撞号（L14）。

### 4.3 payload 的九种形状

| `task_type` | 路由到 | payload 形状 |
|---|---|---|
| `edge_coding` | edge-coding | `template` + `language` + `api` + `params` + `accept[]` |
| `edge_review` | edge-debugging | `code` + `language` + `checks[]` + `rubric` + `context` |
| `edge_advice` | edge-debugging | `question` + `context` + `options[]`（可空） |
| `edge_fix` | edge-coding（→ 再审查） | `code` + `language` + `symptom` + `checks[]` |
| `edge_compute` | 任一具备该 `op` 能力的 S3 | `op` + `input` + `steps` + `format` |
| `edge_smoke` | broadcast | `{}` 或 `{"include":["caps","heap","rssi"]}` |
| `team_ping` | broadcast | `{}`（回传能力表 + 负载 + 在线状态） |
| `cancel` | coordinator 本地 | `target_task_id` + `reason` |
| `query` | coordinator 本地 | `target_task_id`（查状态，不重跑） |

`edge_review` 的 payload 例子：

```json
{
  "code": "void lorenz_step(float *x, float *y, float *z, float dt) {\n  *x += 10.0f * (*y - *x) * dt;\n  *y += (*x * (28.0f - *z) - *y) * dt;\n  *z += (*x * *y - 2.6667f * *z) * dt;\n}",
  "language": "c",
  "checks": ["overflow", "determinism", "memory", "numerical_stability", "style"],
  "rubric": "只报能指名到行的问题；不确定写 unknown，不写 pass",
  "context": "目标板 ESP32-S3，无 FPU 双精度，禁止 malloc"
}
```

`edge_compute` 的 payload 例子（确定性计算，可复现，适合做「免费算力」）：

```json
{
  "op": "ternary_lorenz",
  "input": { "x": 1.0, "y": 1.0, "z": 1.0 },
  "steps": 256,
  "format": "q16.16"
}
```

`payload.code` 内联上限 3072 B；更大的代码/数据用 `artifact_ref`：

```json
{
  "artifact_ref": {
    "path": "/sdcard/tasks/t_20261127T061500Z_7f3a/input.c",
    "bytes": 18422,
    "sha256": "b3f1a1c0e5d4a2b7c9f0e8d6a4b2c0e1f3a5b7c9d1e3f5a7b9c1d3e5f7a9b1c3"
  }
}
```

S3 只认 `/sdcard/` 前缀，**拒绝 `..` 与任何路径跳转**；`sha256` 不符即 `E_ARTIFACT_HASH`。

---

## 5. result 格式（S3 → 中间人 → 电脑）

`result` 回答的是「**跑完了没有，产出是什么**」。判断质量的是 `feedback`（§6），两者分开：中间人可以只转 `result`，电脑可以只要 `result` + `feedback.verdict`。

### 5.1 例子（edge-coding 交付代码）

```json
{
  "v": 1,
  "kind": "result",
  "msg_id": "m_20261127T061502Z_3b81",
  "seq": 17,
  "ts": "2026-11-27T06:15:02.480Z",
  "from": "edge-coding",
  "origin": "atlas",
  "to": "coordinator",
  "cc": ["argus"],
  "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061500Z_b2c9",
  "hop": 2,
  "handoff": { "ball": "coordinator" },
  "transport": { "link": "mesh", "rssi": -58 },
  "body_key": "result",
  "task_id": "t_20261127T061500Z_7f3a",
  "task_type": "edge_coding",
  "status": "ok",
  "routed_to": "edge-coding",
  "attempt": 0,
  "started_at": "2026-11-27T06:15:01.020Z",
  "finished_at": "2026-11-27T06:15:02.470Z",
  "duration_ms": 1450,
  "artifacts": [
    {
      "name": "lorenz_step.c",
      "mime": "text/x-c",
      "bytes": 386,
      "sha256": "9f2c1d4e6a8b0c2d4e6f8a0b2c4d6e8f0a2c4e6f8a0b2c4d6e8f0a2c4d6e8f0a",
      "template": "ternary_lorenz_stepper",
      "content": "static inline int32_t q16_mul(int32_t a, int32_t b) {\n  return (int32_t)(((int64_t)a * b) >> 16);\n}\n\n/* 一次 Lorenz 步进，q16.16 定点 */\nvoid lorenz_step(int32_t *x, int32_t *y, int32_t *z, int32_t dt) {\n  int32_t dx = q16_mul(10 << 16, *y - *x);\n  int32_t dy = *x * ((28 << 16) - *z) - *y;\n  int32_t dz = q16_mul(*x, *y) - q16_mul(174763, *z); /* beta=2.6667 */\n  *x += q16_mul(dx, dt);\n  *y += q16_mul(dy, dt);\n  *z += q16_mul(dz, dt);\n}\n"
    }
  ],
  "metrics": {
    "cpu_ms": 3,
    "heap_free": 214336,
    "heap_min": 198704,
    "psram_free": null,
    "steps_checked": 256
  },
  "self_check": [
    { "check": "no_malloc", "pass": true, "evidence": "grep malloc → 0 处" },
    { "check": "same_input_same_output", "pass": true, "evidence": "重跑 2 次，输出 sha256 相同" },
    { "check": "standalone_compiles", "pass": false, "evidence": "板端无编译器，未验" }
  ],
  "feedback": { "ref": "m_20261127T061502Z_4c02" },
  "review": null,
  "error": null
}
```

`self_check` 里 `pass:false` + `evidence:"板端无编译器，未验"` 是刻意的：**做不到的检查写 false + 原因，不写 true**（L02：未知不是通过）。
`feedback.ref` 指向**执行方自己**发的反馈（`role=self`，`m_20261127T061502Z_4c02`，verdict=`warn`：有一项自检没过）；审查板的反馈是另一条（§6.1，`role=review`），由中间人汇总时挂在 `review` 上。

⚠️ 这段 `lorenz_step` 是**故意留了定标 bug 的教材样本**（F1，`dy` 第一项漏 `q16_mul`），别照抄去跑；正确写法见 §6.1 的 `suggestion`。留 bug 是为了让 §6.1 的审查、§7.2 的学习记录有真实对象——`self_check` 全过却藏着数学错误的代码，正好说明「自检过 ≠ 对」。

### 5.2 字段说明

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `task_id` | string | 是 | 原任务 id，不是新 id；一条链只有这一个 `task_id` |
| `task_type` | enum | 是 | 回抄原任务类型，便于电脑不查表也能核对 |
| `status` | enum | 是 | `ok` / `partial` / `error` / `timeout` / `rejected` / `duplicate` |
| `routed_to` | enum actor | 是 | 实际执行的板子（`edge-coding` / `edge-debugging`），审计路由用 |
| `attempt` | int | 是 | 与 task 的 `attempt` 对应 |
| `started_at` / `finished_at` | string | 是 | 板子本地时间，只作相对参照；跨板比较用 `duration_ms` |
| `duration_ms` | int | 是 | 单调时钟测的耗时，跨板可比 |
| `artifacts` | array | 是 | 产出清单，可为 `[]`（review/advice 的产出在 `feedback` 里） |
| `artifacts[].content` | string \| null | 否 | ≤3072 B 内联；超出为 `null`，用 `path` |
| `artifacts[].path` | string \| null | 否 | SD 卡路径，`content` 为 `null` 时必填 |
| `artifacts[].sha256` | string | 是 | 内容哈希；电脑侧回读校验（对应「先写临时再 cp + sync + 回读 md5」的习惯） |
| `metrics` | object | 是 | `cpu_ms` / `heap_free` / `heap_min` / `psram_free` / `steps_checked`；缺的写 `null` 不写 0 |
| `self_check` | array | 是 | 执行方自己跑的检查，每项 `check` / `pass` / `evidence` |
| `feedback` | object \| null | 否 | `{"ref": msg_id}` 指向**本执行方**的 feedback（`role=self`）；不产生时为 `null`（只有 `duplicate` 允许） |
| `review` | object \| null | 否 | 中间人汇总时附加：`{"verdict","feedback_ref","blocking":bool}`；未经审查为 `null` |
| `error` | object \| null | 否 | `status != ok` 时必填，形状见 §6.4 |
| `duplicate` | bool | 否 | `status=duplicate` 时 `true`，并原样带回首次结果的 `artifacts` |

`status` 与 `feedback.verdict` 是两件事，**不要合并**：

| 情况 | `status` | `verdict` |
|---|---|---|
| 代码产出、自检全过 | `ok` | `pass` |
| 代码产出、有一项自检没过 | `ok` | `warn` |
| 代码产出、审查发现 blocker | `ok` | `fail` |
| 板子跑到一半 heap 不够 | `partial` | `fail` |
| 板子拒绝执行（不安全 / 没能力） | `rejected` | `fail` |
| TTL 到 | `timeout` | `fail` |
| 板子自己崩了 | `error` | `fail` |

---

## 6. feedback 格式（S3 对任务的反馈）

`feedback` 回答的是「**这东西行不行，哪里不行，下一步要什么**」。它是回传链上唯一允许说「不确定」的地方——`verdict=unknown` 必须带 `needs`。

### 6.1 例子（审查板对 5.1 的代码给 warn）

```json
{
  "v": 1,
  "kind": "feedback",
  "msg_id": "m_20261127T061502Z_91df",
  "seq": 9,
  "ts": "2026-11-27T06:15:02.900Z",
  "from": "edge-debugging",
  "origin": "atlas",
  "to": "coordinator",
  "cc": ["argus"],
  "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061502Z_55aa",
  "hop": 4,
  "handoff": { "ball": "coordinator" },
  "transport": { "link": "mesh", "rssi": -71 },
  "body_key": "feedback",
  "task_id": "t_20261127T061500Z_r1a0",
  "for_task_id": "t_20261127T061500Z_7f3a",
  "about": "edge_coding",
  "role": "review",
  "verdict": "warn",
  "score": 0.72,
  "confidence": 0.8,
  "findings": [
    {
      "id": "F1",
      "severity": "major",
      "rule": "overflow",
      "line": 7,
      "message": "dy 的第一项 *x * ((28 << 16) - *z) 是 Q32.32，且乘积先冲破 int32 回绕，再被 q16_mul(dy, dt) 只右移 16 位；量纲比 dx、dz 大 2^16，实测第 10 步 y=860（参考 4.2），256 步不收敛",
      "suggestion": "改成 dy = q16_mul((28 << 16) - *z, *x) - *y;，与 dx、dz 用同一种定标",
      "evidence": "dx、dz 都经 q16_mul 压回 Q16.16；dy 左项未右移，乘积还超 int32 先回绕了"
    },
    {
      "id": "F2",
      "severity": "minor",
      "rule": "style",
      "line": 2,
      "message": "q16_mul 的 int64 乘法在 -O0 下会走 __muldi3，慢 3 倍",
      "suggestion": "加 __attribute__((always_inline))，或对 10.0f 这类常量改移位",
      "evidence": "objdump 未见内联"
    }
  ],
  "advice": [
    { "priority": 1, "text": "把 256 步的轨迹 sha256 写进 self_check，作为 determinism 的证据" },
    { "priority": 2, "text": "beta 用 174763/65536 而不是 2.6667，误差从 1e-4 降到 1e-5" }
  ],
  "anomalies": [
    { "code": "E_TIME_SKEW", "message": "本板 ts 比 coordinator 慢 2 s", "fatal": false }
  ],
  "needs": [],
  "teach": {
    "case_id": "case_20261127T061503Z_c4d1",
    "pair_id": "pair_lorenz_dt_001",
    "outcome": "failure",
    "labels_status": "pending"
  },
  "error": null
}
```

### 6.2 字段说明

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `task_id` | string | 是 | **本条 feedback 自己的任务 id**（审查任务有自己的 id） |
| `for_task_id` | string | 是 | 被评价的那个任务（代码产出任务）。审查链上两者不同，必须分开 |
| `about` | enum | 是 | 反馈的对象类型：`edge_coding` / `edge_review` / `edge_advice` / `edge_fix` / `edge_compute` / `system` |
| `role` | enum | 是 | `self`（执行方自评）/ `review`（审查方）/ `advice`（建议）/ `proxy`（中间人代发，如离线）。同一 `for_task_id` 可以有多条 feedback，靠 `role` 区分、**不互相覆盖** |
| `verdict` | enum | 是 | `pass` / `warn` / `fail` / `unknown`。**没有「大概过了」**；判不了就 `unknown` + `needs` |
| `score` | float \| null | 否 | 0..1；**判不了写 `null`，不写 0**（L02：0 分和没打分是两件事） |
| `confidence` | float | 是 | 0..1，对自家 `verdict` 的信心；规则化审查给 1.0 要能指出规则名 |
| `findings` | array | 是 | 具体问题，可为 `[]` |
| `findings[].severity` | enum | 是 | `blocker` / `major` / `minor` / `info` |
| `findings[].rule` | string | 是 | 触发它的规则名（`determinism` / `overflow` / `memory` / `style` / `security` / `api`） |
| `findings[].line` | int \| null | 是 | 行号；指不到行就 `null`，并在 `message` 里说清位置 |
| `findings[].evidence` | string | 是 | 怎么看到的（读代码 / 重跑 / objdump），一句话 |
| `advice` | array | 是 | 建议，`priority` 小的先做；建议不阻塞，`findings` 里的 blocker 才阻塞 |
| `anomalies` | array | 是 | 环境/链路异常，`fatal` 表示任务结果不可信 |
| `needs` | array | 是 | `{"what","who","blocking"}`：要什么、谁能给、挡不挡路。`verdict=unknown` 时不得为空 |
| `teach` | object | 否 | 学习记录指针：`case_id` / `pair_id` / `outcome` / `labels_status`，见 §7.3 |
| `error` | object \| null | 否 | 形状见 §6.4 |

`verdict` 的硬规则：

1. `pass` 必须有至少一条 `self_check` 或 `findings` 为空 + `confidence >= 0.7` 的理由；否则写 `unknown`。
2. `fail` 至少有一条 `severity >= major` 的 finding，或 `anomalies[].fatal = true`。
3. **审查方不能审自己产出的代码**：`feedback.from == result.from` 时中间人改派另一块板；两块板都不可用时回 `verdict=unknown` + `needs`，**不给自己发 pass**。

### 6.3 feedback 的典型用法

| 场景 | `from` | `verdict` | 关键字段 |
|---|---|---|---|
| 审查产出代码 | edge-debugging | `pass` / `warn` / `fail` | `for_task_id` 指向代码任务，`findings[]` 指到行 |
| 给建议 | edge-debugging | `pass`（有建议）/ `unknown`（信息不足） | `advice[]`，`needs[]` 写清缺什么 |
| 执行失败 | 任意 S3 | `fail` | `error.code` + `findings[].severity=blocker` |
| 板子离线 / 没能力 | coordinator 代发 | `unknown` | `from=coordinator`，`needs[{what:"board online", who:"edge-coding"}]`，**球回电脑**（P5） |

`role=self` 的那条（§5.1 的 `feedback.ref`）长这样，短、只报自己没做到的：

```json
{
  "v": 1, "kind": "feedback", "msg_id": "m_20261127T061502Z_4c02", "seq": 18,
  "ts": "2026-11-27T06:15:02.460Z", "from": "edge-coding", "origin": "atlas",
  "to": "coordinator", "cc": ["argus"], "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061500Z_b2c9", "hop": 2,
  "handoff": { "ball": "coordinator" }, "transport": { "link": "mesh", "rssi": -58 },
  "body_key": "feedback",
  "task_id": "t_20261127T061500Z_7f3a", "for_task_id": "t_20261127T061500Z_7f3a",
  "about": "edge_coding", "role": "self",
  "verdict": "warn", "score": null, "confidence": 1.0,
  "findings": [
    { "id": "F3", "severity": "info", "rule": "api", "line": null,
      "message": "板端无编译器，standalone_compiles 无法验证",
      "suggestion": "由电脑侧编译验证",
      "evidence": "self_check standalone_compiles=false" }
  ],
  "advice": [], "anomalies": [],
  "needs": [ { "what": "在电脑上编译验证生成代码", "who": "atlas", "blocking": false } ],
  "error": null
}
```

`score: null` 是刻意的：**自己给自己打不了分**，只能报「哪项没验」；打分交给审查板。

### 6.4 error 对象与错误码

```json
{
  "code": "E_UNSAFE_CODE",
  "message": "payload 里出现 system() 调用",
  "where": "edge-coding/guard",
  "retryable": false,
  "detail": { "line": 14, "pattern": "system(" }
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `code` | enum | 是 | 下表之一；未知错误用 `E_INTERNAL`，不新造码 |
| `message` | string | 是 | 一句话给人看 |
| `where` | string | 是 | `<节点>/<阶段>`，如 `coordinator/route`、`edge-coding/guard` |
| `retryable` | bool | 是 | 能不能重派；`true` 才允许 `attempt+1` |
| `detail` | object | 否 | 机器可读细节，≤256 B |

| code | 谁发 | 含义 | 可重试 |
|---|---|---|---|
| `E_BAD_JSON` | 任一 | 不是合法 JSON | 否（改完再发） |
| `E_BAD_VERSION` | 任一 | `v != 1` | 否 |
| `E_BAD_KIND` | 任一 | `kind` 不认识或 `body_key` 不符 | 否 |
| `E_BAD_PAYLOAD` | 任一 | `payload` 缺字段/类型错 | 否 |
| `E_UNKNOWN_TYPE` | coordinator | `task_type` 不认识 | 否 |
| `E_NO_ROUTE` | coordinator | 有能力表里没有的板 | 否 |
| `E_ROUTE_CONFLICT` | coordinator | `route_target` 与 `task_type` 冲突 | 否 |
| `E_SELF_REVIEW` | coordinator | 审查方 = 产出方 | 否（改派后重发） |
| `E_CAP_MISSING` | S3 / coordinator | 缺该 `op` 的能力 | 否 |
| `E_UNSAFE_CODE` | coordinator / S3 | 触发 guard 规则（网络、`system()`、越界写） | 否 |
| `E_AUTH` | 任一 | `guard.token` 不匹配 | 否（且不回内容） |
| `E_TOO_BIG` | 任一 | 超单行/单帧/单条上限 | 否（改走 SD） |
| `E_FRAG_TIMEOUT` | 任一 | 分片缺片 | 是 |
| `E_ARTIFACT_HASH` | S3 / coordinator | 重组消息或 SD 文件的 sha256 不符 | 是（重传） |
| `E_DEADLINE` | 任一 | `ttl_ms` 耗尽 | 否（除非电脑重发新 `task_id`） |
| `E_BUSY` | coordinator / S3 | 队列满（16） | 是（退避 200 ms） |
| `E_HOP_LIMIT` | 任一 | `hop > 8` | 否 |
| `E_OUT_OF_MEMORY` | S3 | cJSON/缓冲分配失败 | 是（一次） |
| `E_INTERNAL` | 任一 | 其余一切 | 是（一次） |

---

## 7. log 格式（运转日志 + 学习记录）

两种日志同一个 `kind`、用 `log_type` 分开：`run`（运转流水，给 `tail` 和看门用）、`learn`（成功/失败案例，给学习循环用）。
两者都落地在 SD 卡（`rule.md` §三 的第 3、4 项），电脑侧通过 `query` 或直接读卡取。

### 7.1 运转日志（`log_type = "run"`）

```json
{
  "v": 1,
  "kind": "log",
  "log_type": "run",
  "log_id": "lg_20261127T061500Z_0d7c",
  "seq": 44,
  "ts": "2026-11-27T06:15:00.190Z",
  "from": "coordinator",
  "origin": "atlas",
  "to": "coordinator",
  "cc": [],
  "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061500Z_7f3a",
  "hop": 1,
  "handoff": { "ball": "edge-coding" },
  "body_key": "log",
  "actor": "coordinator",
  "task_id": "t_20261127T061500Z_7f3a",
  "event": "route",
  "peer": "edge-coding",
  "queue_depth": 1,
  "heap_free": 189232,
  "rssi": null,
  "detail": {
    "rule": "T1",
    "task_type": "edge_coding",
    "route_target": "auto",
    "resolved": "edge-coding",
    "ttl_ms": 90000,
    "msg_bytes": 812
  }
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `log_id` | string | 是 | `lg_<UTC>_<4 hex>`；**文件名 = log_id + `.jsonl`** |
| `actor` | enum actor | 是 | 写这条日志的节点 |
| `task_id` | string \| null | 是 | 与任务无关的日志（`boot`）写 `null` |
| `event` | enum | 是 | `boot` / `recv` / `validate` / `route` / `dispatch` / `ack` / `exec_start` / `exec_end` / `guard_reject` / `relay` / `retry` / `expire` / `drop` / `rotate` / `wake` |
| `peer` | enum actor \| null | 否 | 对端；本板内事件写 `null` |
| `queue_depth` | int | 是 | 当前队列长度，满了（16）会在 `detail` 里看到 `E_BUSY` |
| `heap_free` | int | 是 | 字节；`esp_get_free_heap_size()` |
| `rssi` | int \| null | 是 | MESH 链路；串口事件写 `null` |
| `detail` | object | 是 | 事件专属字段，≤256 B。键名不固定，但**不允许塞代码** |

落地规则：

- 文件：`/sdcard/logs/run/YYYYMMDD.jsonl`，一行一条，**append-only**，10 MB 轮转成 `YYYYMMDD.1.jsonl`。
- 顺序：`seq` 单调；发现 `seq` 跳号 → 写一条 `event=drop` 的日志说明丢了几条，不假装没丢（L02）。
- 掉电：每条写完 `fsync`；崩溃后最多丢最后一条。
- 隐私/安全：`guard.token`、完整密钥**永不入日志**，只记前 8 位哈希。

### 7.2 学习记录（`log_type = "learn"`）

对齐 `基础要求.md` §五：**成功和失败对照存储**、**三行标签（输入/动作/判别变量）由人写**、**归因不能投票，用复现**。
所以一条学习记录被硬拆成三块：机器写的事实 `observed`、人写的标签 `labels`、机械判据 `judge`。**AI 只能写 `observed` 和 `judge`，不能写 `labels`。**

```json
{
  "v": 1,
  "kind": "log",
  "log_type": "learn",
  "log_id": "lg_20261127T061503Z_a1f0",
  "seq": 12,
  "ts": "2026-11-27T06:15:03.100Z",
  "from": "edge-debugging",
  "origin": "atlas",
  "to": "coordinator",
  "cc": ["argus"],
  "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061502Z_91df",
  "hop": 4,
  "handoff": { "ball": "coordinator" },
  "body_key": "log",
  "actor": "edge-debugging",
  "case_id": "case_20261127T061503Z_c4d1",
  "pair_id": "pair_lorenz_dt_001",
  "task_id": "t_20261127T061500Z_7f3a",
  "task_type": "edge_coding",
  "template": "ternary_lorenz_stepper",
  "outcome": "failure",
  "observed": {
    "symptom": "第 1 步 y 就从 1.26 变成 0.99；第 10 步 x/y/z = 353/860/-135（参考 2.0/4.2/1.1），256 步都不收敛。同一输入重跑结果相同，所以不是不确定性",
    "evidence": [
      { "kind": "run", "ref": "lg_20261127T061502Z_77b1", "note": "同一输入重跑两次结果相同——不是不确定性，是定标错" },
      { "kind": "file", "ref": "/sdcard/results/t_20261127T061500Z_7f3a/trace.bin", "sha256": "c1d2e3f4a5b6c7d8e9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2" }
    ],
    "repro": {
      "a": "run_A: dy = q16_mul((28 << 16) - *z, *x) - *y;（与 dx、dz 同一定标）",
      "b": "run_B: dy = *x * ((28 << 16) - *z) - *y;（第一项 Q32.32，未右移 16）",
      "same_input": true,
      "only_discriminant_differs": true,
      "diff": "A 与参考轨迹 256 步逐步一致；B 第 10 步 y=860（参考 4.2），256 步后 y≈5860 vs 9.7"
    }
  },
  "labels": {
    "input": "「给 ternary_lorenz_stepper 写 q16.16 的 lorenz_step」",
    "action": "dy 的第一项改用 q16_mul 定标，与 dx、dz 一致",
    "discriminant": "dy 是否和 dx、dz 一样用 q16_mul 把结果压回 Q16.16"
  },
  "labels_status": "filled",
  "labels_author": "user",
  "attributed_by": "repro",
  "judge": {
    "mechanical": "pass",
    "checked_by": "tools/pair_diff.py",
    "checked_at": "2026-11-27T06:20:00.000Z",
    "note": "A/B 两条记录除 discriminant 一列外无其它差异"
  },
  "tags": ["determinism", "fixed-point", "lorenz"],
  "promoted": false
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `case_id` | string | 是 | `case_<UTC>_<4 hex>`；一个案例一条记录 |
| `pair_id` | string | 是 | 成功/失败成对存：同一个 `pair_id` 下最多一条 `success`、一条 `failure`；只写一半也允许，但 `promoted` 不能为 `true` |
| `task_id` / `task_type` / `template` | — | 是 | 哪个任务、哪类、哪个模板；用于统计「哪个模板老失败」 |
| `outcome` | enum | 是 | `success` / `failure`（没有 `partial`：判不清就是不写案例） |
| `observed` | object | 是 | **机器可写**的事实：症状、证据、复现。`evidence[].ref` 必须指到能复查的文件/日志 |
| `observed.repro` | object | 是 | 复现：`a` / `b` 两次的做法、`same_input`、`only_discriminant_differs`、`diff` |
| `labels` | object \| null | 是 | **人写**的三行：`input` / `action` / `discriminant`；没写时为 `null` |
| `labels_status` | enum | 是 | `pending`（等用户写）/ `filled` |
| `labels_author` | string \| null | 是 | `filled` 时必须是 `"user"`；AI 代写即视为无效记录 |
| `attributed_by` | enum | 是 | 只能 `repro`；写 `vote` / `consensus` 的记录不进统计 |
| `judge` | object | 是 | 只判机械的事：两条记录除判别变量外还有没有别的差别 |
| `tags` | array\<string\> | 是 | 检索用，≤8 个 |
| `promoted` | bool | 是 | 是否已提炼进 `教训.md`（对应 L 编号）；提炼由 Claude/ARGUS 做 |

落地规则：

- 文件：`/sdcard/logs/learn/YYYYMM.jsonl`，一条一行；`pair_id` 索引另存 `/sdcard/logs/learn/pairs.idx`（一行 `pair_id outcome case_id`）。
- `labels_status=pending` 的记录**不进 success/failure 统计**，只进「待人工标注」队列；电脑侧 `query` 能列出它们。
- 学到的东西要进 `教训.md` 时，由电脑侧 agent 写，**不自动推**：SD 卡上的案例是原料，教训是人的结论。

---

## 8. 路由规则（中间人怎么走）

中间人是**唯一**做路由决策的节点。S3 不做二次路由，只回 `result` + `feedback`；电脑不直连 S3。

### 8.1 路由表

| `task_type` | 目标 | 追加一跳 | 依据 | 显式 `route_target` 冲突时 |
|---|---|---|---|---|
| `edge_coding` | `edge-coding` | 有 `review.blocking=true` 时追加 `edge_review` | 产出代码的只有 N8R8 | `edge-debugging` → `E_ROUTE_CONFLICT` |
| `edge_review` | `edge-debugging` | 无 | 审查归 N16R8 | `edge-coding` → `E_ROUTE_CONFLICT`（拒绝自审） |
| `edge_advice` | `edge-debugging` | 无 | 建议归 N16R8 | 同上 |
| `edge_fix` | `edge-coding` | **总是**追加 `edge_review`（`blocking=true`） | 改代码 + 复审成对 | 同上 |
| `edge_compute` | 按能力表选（§8.5） | 无 | 任一板声明了该 `op` | 显式目标缺能力 → `E_CAP_MISSING` |
| `edge_smoke` | `broadcast` | 无 | 探活 + 能力表 | 显式单板 → 只问那一块 |
| `team_ping` | `broadcast` | 无 | 同上 | 同上 |
| `cancel` | coordinator 本地 | 无 | 只改队列，不转发 | 显式目标被忽略，日志记 `detail.ignored_target` |
| `query` | coordinator 本地 | 无 | 查缓存结果/队列 | 同上 |
| 其他 | — | — | **不猜** | `E_UNKNOWN_TYPE` |

补充规则：

- **角色不互换**：`edge-review` 永远不去 N8R8，`edge_coding` 永远不去 N16R8。板子离线时**不降级代做**，回 `E_NO_ROUTE` + `needs`，把球交回电脑（P2/P5）。
- `broadcast` 只允许 `edge_smoke` / `team_ping`；其他类型写 `route_target=broadcast` → `E_ROUTE_CONFLICT`。
- `edge_fix` 的追加审查若失败（审查板离线），`blocking=true` 时整体 `status=partial`、`verdict=unknown`，代码照样回传并标注「未审」。

### 8.2 路由改写与 ball

中间人转发时**只动这 8 个字段**，其余原样：

| 字段 | 改成 |
|---|---|
| `msg_id` | 新生成的 `m_...`（新的一跳就是一封新信） |
| `from` | `coordinator` |
| `to` | 解析出的目标 S3 |
| `hop` | `hop + 1`（> 8 丢弃） |
| `reply_to` | 收到的那条 `msg_id` |
| `route_target` | 解析结果（`edge-coding` / `edge-debugging`），保留 `auto` 的原值到日志 `detail.route_target` |
| `handoff.ball` | 目标 S3 |
| `ttl_ms` | 剩余值 = 原 `ttl_ms` − 已排队/传输耗时；≤0 直接 `E_DEADLINE` |

不改：`task_id`、`trace_id`、`origin`、`payload`、`constraints`、`guard`、`review`、`priority`、`attempt`、`max_attempts`。

**ball 与信箱的对应**：

| 信箱 | 本协议 | 差别 |
|---|---|---|
| 信头 `发件：xxx 收件：yyy 抄送：argus` | `from` / `to` / `cc` | 一致 |
| 信末 `ball: xxx` | `handoff.ball` | **语义相同**（下一步谁动）。差别只在载体：信箱的 ball 写在文件末尾等人来读；这里随每条消息携带、**每跳改写**，收到即接 |
| 文件末尾 `EOF` | 串口 `\n`；MESH `frag.eof=true` | 一致：没有 EOF 就不算写完 |
| 文件名 `0169-atlas-<ts>.md` | `msg_id` 同时作日志文件名 | 一致（L14） |

ball 的三条硬规则：

1. 一条消息只有一个 `handoff.ball`；数组、`null`、逗号分隔都非法。
2. `handoff.ball` 必须是**真实会动的节点**。板子离线时不能把球给它——改写为 `coordinator`，由中间人回 `feedback(unknown)` 再把球给 `origin`。
3. 看见球在自己手上却不处理，就是静默（L11）。中间人因此有个 30 s 定时器：队列里有任务、球在自己手上、又没在等任何回包 → 记 `run_log(event=wake)` 并重试派发一次；仍失败则回 `E_NO_ROUTE`。

### 8.3 判定算法（中间人的 `route()`）

```python
def on_message(line, now_ms):
    msg = cjson_parse(line)
    if msg is None:            return reject("E_BAD_JSON")
    if msg.v != 1:             return reject("E_BAD_VERSION")
    if msg.body_key != msg.kind or msg.kind not in KINDS:
                               return reject("E_BAD_KIND")
    if msg.to != SELF:         return None          # 不是给我的，不回话
    if msg.hop > 8:            return drop("E_HOP_LIMIT")
    if msg.kind == "task":     return on_task(msg, now_ms)
    if msg.kind == "result":   return on_result(msg, now_ms)
    if msg.kind == "feedback": return on_feedback(msg, now_ms)

def on_task(msg, now):
    t = msg
    log_event("recv", t.task_id, detail={"bytes": len(line)})
    if seen(t.task_id, window_ms=600000):          # 幂等，P4
        return send_cached_result(t.task_id, status="duplicate")
    route = resolve(t)
    if route.error:
        log_event("drop", t.task_id, detail={"code": route.error})
        return send_feedback(t, verdict="unknown", code=route.error,
                             ball=t.origin)          # 球回电脑，P5
    if route.target == LOCAL:                      # cancel / query
        return handle_local(t)
    if t.task_type == "edge_coding" and t.review and t.review.blocking:
        t.pipeline = [route.target, "edge-debugging"]
    enqueue(t, route.target, now)
    log_event("route", t.task_id, peer=route.target,
              detail={"rule": route.rule, "resolved": route.target})
    drain(now)

def resolve(t):
    if t.task_type in ("cancel", "query"):         return LOCAL
    default = TABLE.get(t.task_type)
    if default is None:                            return Error("E_UNKNOWN_TYPE")
    if t.route_target == "auto":
        target = default
    elif t.route_target == "broadcast":
        if t.task_type not in ("edge_smoke", "team_ping"):
            return Error("E_ROUTE_CONFLICT")
        target = BROADCAST
    else:
        target = t.route_target
        if target not in COMPATIBLE[t.task_type]:
            return Error("E_ROUTE_CONFLICT")
    if target == BROADCAST:                        return Route(BROADCAST, "T5")
    if t.task_type == "edge_compute":
        target = pick_by_capability(t.payload.op)
        if target is None:                         return Error("E_CAP_MISSING")
    if not board_online(target, stale_ms=30000):   return Error("E_NO_ROUTE")
    return Route(target, "T%d" % TABLE_ORDER[t.task_type])

def drain(now):
    while queue and inflight < (1 if any_p0 else MAX_INFLIGHT):
        t, target = queue.pop_min(key=lambda x: (
            PRIO_RANK[x.priority],                    # P0 < P1 < P2 < P3
            x.ttl_deadline_ms,                        # 先到期先做
            x.seq))
        if t.ttl_deadline_ms <= now:
            send_feedback(t, verdict="fail", code="E_DEADLINE", ball=t.origin)
            continue
        forward(t, target)                            # 8 个字段改写，§8.2
        log_event("dispatch", t.task_id, peer=target)
```

`TABLE` / `COMPATIBLE` / `TABLE_ORDER` 就是 §8.1 那张表，写进固件时逐行对照；**不允许在代码里出现表外的默认分支**。

### 8.4 队列、超时、幂等、重试

| 规则 | 具体 |
|---|---|
| 排序键 | `(优先级, ttl_deadline_ms, seq)`，稳定排序，结果可复现（L12：判据是能查到的东西） |
| P0 | 最多 1 个在飞；跳过队列直接派；**不抢占**已开始执行的任务 |
| 并发 | 每块 S3 同时只跑 1 个任务（单核执行 + 一块屏幕），`MAX_INFLIGHT = 1` |
| 队列满 | 深度 ≥16 → `ack(busy)`，`retryable=true`，退避 200 ms；不丢任务 |
| TTL 检查点 | 收到时、入队后、派发前、回传前，共 4 处；任一 ≤0 → `E_DEADLINE` |
| 幂等窗口 | 600 s；缓存键 `task_id`；命中回 `status=duplicate` + 首次 `artifacts` |
| 重试 | 仅 `error.retryable` 且 `attempt < max_attempts`；退避 `200ms × 2^attempt` |
| 重试不换角色 | 重派还是同一块板；换板等于换实现，必须电脑发新任务 |
| 结果缓存 | 最近 32 条 `task_id → result`，掉电即失（掉电后重复任务按新任务跑） |

### 8.5 能力表（`team_ping` 的产出）

每块 S3 上电、心跳、`team_ping` 时上报；中间人缓存 30 s，超时视为离线。

```json
{
  "actor": "edge-coding",
  "board": "s3-n8r8",
  "online": true,
  "fw": "0.1.0",
  "caps": [
    "edge_coding.template.ternary_lorenz_stepper",
    "edge_coding.template.q16_mul",
    "edge_compute.ternary_lorenz",
    "edge_review.static"
  ],
  "limits": { "max_payload_bytes": 16384, "max_runtime_ms": 5000, "psram": false },
  "heap_free": 214336,
  "queue_depth": 0,
  "rssi": -58,
  "last_seen_ms": 1450
}
```

`edge_compute` 的选板顺序（确定性，可复现）：

1. `caps` 里含 `edge_compute.<op>` 的板；
2. 取 `queue_depth` 最小；
3. 仍并列 → 按 `actor` 字典序（`edge-coding` < `edge-debugging`）。

**不允许**「哪块先回就用哪块」——那会让同一任务两次跑在不同板上，结果无法对照（违背学习循环的复现要求）。

### 8.6 走不通时怎么办（全部要说话）

| 情况 | 中间人动作 | 回给电脑的东西 |
|---|---|---|
| 目标板离线 > 30 s | 不排队等待 | `feedback(verdict=unknown, error.code=E_NO_ROUTE, needs=[{what:"board online", who:"edge-coding", blocking:true}])`，球回 `origin` |
| 队列满 | 不丢 | `ack(busy)` + `error.retryable=true` |
| TTL 耗尽 | 移出队列 | `result(status=timeout)` + `feedback(fail, E_DEADLINE)` |
| 类型不认识 | 不猜 | `feedback(unknown, E_UNKNOWN_TYPE)` + 合法类型清单放 `advice` |
| 显式目标与类型冲突 | 不改道 | `feedback(unknown, E_ROUTE_CONFLICT)` + `detail.target` / `detail.expected` |
| 审查方 = 产出方 | 不给自己发 pass | `feedback(unknown, E_SELF_REVIEW)` + `needs` 指向另一块板或人 |
| 板子执行中崩了 | 重新上线后按 `task_id` 判重 | `feedback(fail, E_INTERNAL)`；重试由电脑决定 |

---

## 9. 端到端例子：电脑派 `edge_coding` → 路由 → 执行 → 回传

场景：ATLAS 要一个 **q16.16 定点 Lorenz 步进函数**，要求产出代码 + 审查，`review.blocking=true`。

```
 电脑(atlas)        中间人(coordinator)        N8R8(edge-coding)        N16R8(edge-debugging)
     │                     │                        │                        │
 ① task(auto) ───────────►│                        │                        │
     │◄──── ② ack ─────────│                        │                        │
     │                     │──── ③ task ───────────►│                        │
     │                     │◄─── ④ result+self fb ──│                        │
     │                     │──── ⑤ task(edge_review) ───────────────────────►│
     │                     │◄─── ⑥ feedback(review) + learn log ────────────│
     │◄── ⑦ result(汇总) ──│                        │                        │
```

### 9.1 七跳总表（④b 是 ④ 的伴生反馈，不算独立一跳）

| 跳 | `msg_id` | `task_id` | `from → to` | `hop` | `ball` | `kind` |
|---|---|---|---|---|---|---|
| ① | `m_20261127T061500Z_7f3a` | `t_20261127T061500Z_7f3a` | atlas → coordinator | 0 | coordinator | task |
| ② | `m_20261127T061500Z_a4d2` | 同上 | coordinator → atlas | 1 | edge-coding | ack |
| ③ | `m_20261127T061500Z_b2c9` | 同上 | coordinator → edge-coding | 1 | edge-coding | task |
| ④ | `m_20261127T061502Z_3b81` | 同上 | edge-coding → coordinator | 2 | coordinator | result |
| ④b | `m_20261127T061502Z_4c02` | 同上 | edge-coding → coordinator | 2 | coordinator | feedback（`role=self`） |
| ⑤ | `m_20261127T061502Z_55aa` | `t_20261127T061500Z_r1a0` | coordinator → edge-debugging | 3 | edge-debugging | task |
| ⑥ | `m_20261127T061502Z_91df` | `t_20261127T061500Z_r1a0` | edge-debugging → coordinator | 4 | coordinator | feedback（`role=review`） |
| ⑦ | `m_20261127T061503Z_2e77` | `t_20261127T061500Z_7f3a` | coordinator → atlas | 5 | atlas | result（汇总） |

①②④⑥ 的完整 JSON 分别在 §4.1、§2.4、§5.1、§6.1，④b（`role=self`）在 §6.3；下面补三块前面没展开的：**③ 路由改写后的任务**、**⑤ 自动追加的审查任务**、**⑦ 汇总回传**。

### 9.2 ③ 中间人改写后转给 N8R8（`hop=1`）

```json
{
  "v": 1,
  "kind": "task",
  "msg_id": "m_20261127T061500Z_b2c9",
  "seq": 45,
  "ts": "2026-11-27T06:15:00.240Z",
  "from": "coordinator",
  "origin": "atlas",
  "to": "edge-coding",
  "cc": ["argus"],
  "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061500Z_7f3a",
  "hop": 1,
  "handoff": { "ball": "edge-coding" },
  "transport": { "link": "mesh", "rssi": -58 },
  "body_key": "task",
  "task_id": "t_20261127T061500Z_7f3a",
  "task_type": "edge_coding",
  "priority": "P1",
  "deadline": "2026-11-27T06:16:30.000Z",
  "ttl_ms": 89400,
  "route_target": "edge-coding",
  "attempt": 0,
  "max_attempts": 1,
  "idempotent": true,
  "payload": {
    "template": "ternary_lorenz_stepper",
    "language": "c",
    "api": "void lorenz_step(float *x, float *y, float *z, float dt)",
    "params": { "sigma": 10.0, "rho": 28.0, "beta": 2.6667, "dt": 0.01, "fixed_point": "q16.16" },
    "accept": ["standalone_compiles", "same_input_same_output", "no_malloc", "no_float_trig"]
  },
  "constraints": { "max_bytes": 2048, "max_runtime_ms": 3000, "allow_network": false, "allow_fs": false, "language_std": "c99" },
  "guard": { "token": "sha256:5f1c0b7e", "sandbox": "static-only", "net_watcher": "observe" },
  "review": { "by": "edge-debugging", "blocking": true }
}
```

与 ① 相比只有 §8.2 那 8 个字段变了；`task_id` / `payload` / `guard` 原样——这是「电脑说一次，S3 不需要电脑再说一遍」的关键。

### 9.3 ⑤ 代码回来了，中间人自动追加审查（`task_id` 是新的）

```json
{
  "v": 1,
  "kind": "task",
  "msg_id": "m_20261127T061502Z_55aa",
  "seq": 47,
  "ts": "2026-11-27T06:15:02.520Z",
  "from": "coordinator",
  "origin": "atlas",
  "to": "edge-debugging",
  "cc": ["argus"],
  "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061502Z_3b81",
  "hop": 3,
  "handoff": { "ball": "edge-debugging" },
  "transport": { "link": "mesh", "rssi": -71 },
  "body_key": "task",
  "task_id": "t_20261127T061500Z_r1a0",
  "task_type": "edge_review",
  "priority": "P1",
  "deadline": "2026-11-27T06:16:30.000Z",
  "ttl_ms": 45000,
  "route_target": "edge-debugging",
  "attempt": 0,
  "max_attempts": 1,
  "idempotent": true,
  "payload": {
    "code": "static inline int32_t q16_mul(int32_t a, int32_t b) {\n  return (int32_t)(((int64_t)a * b) >> 16);\n}\n\n/* 一次 Lorenz 步进，q16.16 定点 */\nvoid lorenz_step(int32_t *x, int32_t *y, int32_t *z, int32_t dt) {\n  int32_t dx = q16_mul(10 << 16, *y - *x);\n  int32_t dy = *x * ((28 << 16) - *z) - *y;\n  int32_t dz = q16_mul(*x, *y) - q16_mul(174763, *z); /* beta=2.6667 */\n  *x += q16_mul(dx, dt);\n  *y += q16_mul(dy, dt);\n  *z += q16_mul(dz, dt);\n}\n",
    "language": "c",
    "checks": ["overflow", "determinism", "memory", "numerical_stability", "style"],
    "rubric": "只报能指名到行的问题；不确定写 unknown，不写 pass",
    "context": "目标板 ESP32-S3；由 edge-coding 产出，任务 t_20261127T061500Z_7f3a；只审不改，除非 task_type=edge_fix"
  },
  "constraints": { "max_bytes": 4096, "max_runtime_ms": 3000, "allow_network": false, "allow_fs": false, "language_std": "c99" },
  "guard": { "token": "sha256:5f1c0b7e", "sandbox": "static-only", "net_watcher": "observe" },
  "review": null
}
```

注意：**审查任务带自己的 `task_id`，用 `reply_to` 和 `payload.context` 指回原任务**；`feedback.for_task_id` 再把两者连起来。中间人不会把审查结果塞回原 `result`，而是另发一条。

（审查结果见 §6.1：`verdict=warn`，F1 = `dy` 第一项漏了 `q16_mul` 定标。）

### 9.4 ⑦ 中间人汇总回传给电脑

```json
{
  "v": 1,
  "kind": "result",
  "msg_id": "m_20261127T061503Z_2e77",
  "seq": 49,
  "ts": "2026-11-27T06:15:03.400Z",
  "from": "coordinator",
  "origin": "atlas",
  "to": "atlas",
  "cc": ["argus"],
  "trace_id": "tr_20261127T061500Z_7f3a",
  "reply_to": "m_20261127T061500Z_7f3a",
  "hop": 5,
  "handoff": { "ball": "atlas" },
  "transport": { "link": "serial", "rssi": null },
  "body_key": "result",
  "task_id": "t_20261127T061500Z_7f3a",
  "task_type": "edge_coding",
  "status": "ok",
  "routed_to": "edge-coding",
  "attempt": 0,
  "started_at": "2026-11-27T06:15:01.020Z",
  "finished_at": "2026-11-27T06:15:02.470Z",
  "duration_ms": 1450,
  "artifacts": [
    {
      "name": "lorenz_step.c",
      "mime": "text/x-c",
      "bytes": 386,
      "sha256": "9f2c1d4e6a8b0c2d4e6f8a0b2c4d6e8f0a2c4e6f8a0b2c4d6e8f0a2c4d6e8f0a",
      "template": "ternary_lorenz_stepper",
      "content": "static inline int32_t q16_mul(int32_t a, int32_t b) {\n  return (int32_t)(((int64_t)a * b) >> 16);\n}\n\n/* 一次 Lorenz 步进，q16.16 定点 */\nvoid lorenz_step(int32_t *x, int32_t *y, int32_t *z, int32_t dt) {\n  int32_t dx = q16_mul(10 << 16, *y - *x);\n  int32_t dy = *x * ((28 << 16) - *z) - *y;\n  int32_t dz = q16_mul(*x, *y) - q16_mul(174763, *z); /* beta=2.6667 */\n  *x += q16_mul(dx, dt);\n  *y += q16_mul(dy, dt);\n  *z += q16_mul(dz, dt);\n}\n"
    }
  ],
  "metrics": { "cpu_ms": 3, "heap_free": 214336, "heap_min": 198704, "psram_free": null, "steps_checked": 256 },
  "self_check": [
    { "check": "no_malloc", "pass": true, "evidence": "grep malloc → 0 处" },
    { "check": "same_input_same_output", "pass": true, "evidence": "重跑 2 次，输出 sha256 相同" },
    { "check": "standalone_compiles", "pass": false, "evidence": "板端无编译器，未验" }
  ],
  "feedback": { "ref": "m_20261127T061502Z_4c02" },
  "review": { "verdict": "warn", "feedback_ref": "m_20261127T061502Z_91df", "blocking": true },
  "error": null
}
```

电脑侧（ATLAS）看到这条只需要做三件事：

1. `review.verdict=warn` + 指到 `feedback_ref` → 决定改不改；
2. `artifacts[].sha256` 回读校验；
3. 把 `self_check` 里 `pass:false` 的 `standalone_compiles` 放到电脑的编译器上补测——**板子做不到的事明确留给电脑**，不假装做过。

至此一条链闭环：**1 个 `task_id`、1 个 `trace_id`、5 跳、2 条 feedback、1 条 learn case**。

---

## 10. 与两套现成约定对齐

### 10.1 Claude Code subagent harness → mini-team

| harness 的做法 | 本协议对应 | 为什么这样落 |
|---|---|---|
| 主 agent 派子 agent 时给完整任务描述与边界 | `task.payload` + `constraints` + `guard`，**自包含** | S3 没有上一轮上下文，任务必须一次说清 |
| 子 agent 只回结论，不回过程 | `result` 只带 `artifacts` / `metrics` / `self_check`；过程进 `run_log` | 回传链路窄，过程留给 SD |
| 子 agent 不能再生子 agent | S3 不路由，`task` 只收不发 | 中间人是唯一决策点，防环 |
| 工具白名单 / 权限 | `constraints.allow_network=false`、`allow_fs`、`guard.sandbox` | 边缘代码默认不联网、不落盘 |
| 大输出落文件、回路径 | `artifact_ref`（入）、`artifacts[].path`（出） | 1024 B 帧装不下代码 |
| 超时 / 取消 | `ttl_ms` + `cancel` / `query` | 板子无 RTC，只能用相对时间 |
| 结果可信度分层 | `status`（跑没跑成）× `verdict`（好不好） | 两件事合并会导致「没跑」被读成「通过」 |
| 一次一个子任务、彼此隔离 | 每板 `MAX_INFLIGHT=1`，单任务单上下文 | 复现要求同一任务不能跑在不同板上 |
| 父 agent 汇总 | coordinator 汇总 `result` + `review`，一次回电脑 | 电脑只读一条，省 token |

### 10.2 电脑 multiagent 信箱 → 本协议

| 信箱 | 本协议 | 备注 |
|---|---|---|
| `发件 / 收件 / 抄送` | `from` / `to` / `cc` | `cc` 默认 `["argus"]` |
| `ball: xxx` | `handoff.ball` | 每跳改写，恰好一个（P3） |
| `EOF` | 串口 `\n`；MESH `frag.eof` | 无 EOF 不算写完 |
| 编号 + 文件名（`0169-atlas-1795636617.md`） | `msg_id`（同时作日志文件名） | L14：编号会撞，文件名不会 |
| 「只读证据包、diff」 | `result.artifacts` + `feedback.findings[].evidence` | 电脑侧不必回读全部日志 |
| 大循环收尾汇总 | `review` 块 + 一次汇总 `result` | 对应「三方最终信 → 汇总信」 |
| 教训编号 L## | `tags` + `promoted` | 案例在 SD，教训在电脑 |

**与信箱唯一的实质差别是「推」还是「拉」**：信箱是文件，人/程序去读；本协议是消息，收到即接。为了让两者行为一致，`handoff.ball` 的含义固定为「下一步必须动的那个节点」——所以 `ack` 的收件人是 `atlas`，球却给 `edge-coding`：收条让人知道进度，真正要动的是 N8R8。

---

## 11. 落地：最小可行子集与顺序

### 11.1 v0 必须实现（跑通最小闭环）

| 项 | 范围 |
|---|---|
| 信封印证 | `v` / `kind` / `msg_id` / `seq` / `from` / `origin` / `to` / `hop` / `handoff.ball` / `body_key` |
| `task` | `task_id` / `task_type` / `priority` / `ttl_ms` / `route_target` / `payload`（只 3 种：`edge_coding`、`edge_compute`、`team_ping`） |
| `result` | `status` / `routed_to` / `duration_ms` / `artifacts[]`（`content` 内联即可）/ `metrics` / `self_check` |
| `feedback` | `verdict` / `findings[]` / `advice[]` / `needs[]` / `error` |
| 路由 | §8.1 表 + §8.2 改写 + §8.4 队列/TTL/幂等 |
| 日志 | `run` 全事件；`learn` 只写 `observed`（`labels` 留 `null` + `pending`） |
| 传输 | 串口 NDJSON + MESH 单帧（≤1024 B），**v0 不分片，超了回 `E_TOO_BIG`** |

v0 可以先不做：`frag` 分片、`artifact_ref`、`edge_fix` 的自动复审、`cancel/query` 的持久化、`feedback.score`。

### 11.2 实施顺序（每步都能单独验收）

1. **中间人改 `ai_console_task`**：256 B → 4096 B 静态行缓冲，cJSON 解析 + 信封校验，错误按 §6.4 回。
2. **`team_ping` + 能力表**：两块 S3 上电广播，中间人缓存 30 s，串口打印能力表。
3. **`edge_compute` 单跳**：不涉及代码生成，先证明「派 → 跑 → 回 → 写日志」闭环。
4. **`edge_coding` + `edge_review` 两跳**：接上 `review.blocking` 与 `E_SELF_REVIEW`。
5. **`learn` 日志 + SD 落地**：`observed` 由板子写，`labels` 留给用户；`query` 能列出 `pending`。

### 11.3 待定（诚实标注，别在文档里假装已定）

| # | 待定 | 影响 |
|---|---|---|
| Q1 | 串口是否与现有 `ai_console` 共用一条 UART | 共用则要区分「人打的 JSON」和「任务 JSON」，建议加 `"kind"` 之外的入口标记或第二条 UART |
| Q2 | MESH root 固定给中间人还是动态选 | 影响 `board_online()` 的判据与重连 |
| Q3 | 板端是否能编译/链接验证代码 | 不能则 `standalone_compiles` 永远 `false`，由电脑补测 |
| Q4 | 代码模板清单（`template` 枚举）能覆盖多少边缘任务 | 决定「省 token」的真实收益 |
| Q5 | 板子时钟来源（上电计数 / 电脑对时 / NTP） | 只影响 `ts` 显示，`ttl_ms` 不受影响 |
| Q6 | SD 卡写入寿命与日志保留期 | 决定 `run` 日志采样率（全量 or 只记状态变化） |
| Q7 | net watcher 怎么消费 mini-team 的 `run`/`feedback` | 目前只定义 `cc: ["argus"]`；接入方式未定 |
| Q8 | `guard.token` 的密钥分发与轮换 | 定不下来就先「串口物理隔离 + 空 token 校验」，别假装有认证 |

---

## 12. 验收清单（写完固件逐条测）

每一条都要有**能跑出来的证据**，不是读代码（L01）。

| # | 测什么 | 期望 |
|---|---|---|
| 1 | 4096 B 整行 | 正常解析；4097 B → `E_TOO_BIG`，且下一行不受污染 |
| 2 | 缺 `task_id` / `payload` | `E_BAD_PAYLOAD`，**不进队列** |
| 3 | `task_type: "foo"` | `E_UNKNOWN_TYPE`，`feedback.ball=origin` |
| 4 | `edge_review` + `route_target: "edge-coding"` | `E_ROUTE_CONFLICT`，不派发 |
| 5 | 同 `task_id` 600 s 内发两次 | 第二次 `status=duplicate`；`run_log` 里只有 1 条 `exec_start` |
| 6 | 999 B 与 1500 B 消息各一条 | 前者单帧、后者分片；重组后 sha256 与原文一致 |
| 7 | 拔掉 N16R8 再发 `edge_review` | 30 s 内 `E_NO_ROUTE` + `needs` 非空 + 球回电脑 |
| 8 | `ttl_ms=100` 的 `edge_compute` | `status=timeout` + `E_DEADLINE`，队列被清 |
| 9 | 人为丢一条 `seq` | 日志出现 `event=drop`，且写明丢了几条 |
| 10 | `learn` 记录 `labels_status=pending` | `labels=null`、`labels_author=null`，不进 success/failure 统计 |
| 11 | `handoff.ball` 缺字段 / 写成数组 | 拒收并记 `E_BAD_PAYLOAD` |
| 12 | 本文所有 `json` 代码块 | `python3 -m json.tool` 全部通过 |

第 12 条是写这份文档时的自检项：**例子不是示意，是能直接喂给 `cJSON_Parse` 的字节**。

---

## 13. 版本历史

| 版本 | 日期 | 改了什么 |
|---|---|---|
| v1 | 2026-11-27 | 首版：信封、task/result/feedback/log（run+learn）、路由表与算法、端到端七跳、harness/信箱映射、验收清单 |

未决字段一律不加「占位」；要加就升 `v`。

