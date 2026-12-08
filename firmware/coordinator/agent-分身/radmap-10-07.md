# mini team 能力实测（10-07，Logos，2026-11-27）

对象：中间人（经典 ESP32，`/dev/cu.usbserial-COORD`）+ 两块 S3。
方法：**不做任何固件改动、不烧写**，只从电脑串口按 `JSON_SCHEMA.md` 的意图发 NDJSON，
逐字节抓原始回包（115200 8N1，自己按 `\n` 切帧，不依赖 pyserial 的 readline）。
裁决归 Gary；这里的「对错」是 Logos 自己核的，核法写在每一行。

## 0. 链路自检（`team_ping`）

```
[  9.60s SEND 127 B] {"kind":"task","task_type":"team_ping","from":"deepseek","to":"coordinator","pad":"xxx..."}
[  9.71s] [route] task -> mesh broadcast: {"kind":"task","task_type":"team_ping",...}
[ 10.47s] [mesh] {"kind":"result","status":"ok","task_type":"team_ping","from":"edge-coding","to":"coordinator","unit":"A"}
[ 10.52s] [mesh] {"kind":"result","status":"ok","task_type":"team_ping","from":"edge-debugging","to":"coordinator","unit":"B"}
```

| 项 | 值 |
|---|---|
| 在线板子 | **2/3**（S3 A `edge-coding` unit A、S3 B `edge-debugging` unit B 都在线；中间人自己在线） |
| 路由回声（串口一发到 `[route]`） | 0.05–0.11 s |
| 端到端 RTT（发到两块都回） | A 0.21–1.03 s，B 0.21–0.98 s（4 次 `team_ping`/`edge_compute` 取范围） |
| 应用层丢包 | **0/10**（5 条任务 × 2 块板，全部有回包） |
| 链路诊断 | 抓包期间出现 4 次 ESP-MESH 自身日志 `xseqno duplicate check failure` / `xseqno loss`（`cidx[0]`/`cidx[1]` 各 2 次），属 mesh 序号重排，**没有导致任务丢包** |
| 第三块板 | `S3 N8R8`（`BOARD-A`）没插 USB，但通过 mesh 在线；`OTHER-PORT` 这个口没用到 |

## 1. 派了什么 / 回了什么 / 对错

### T1 边缘审查（`edge_review`，`window_limits.py` 的纯函数）

派发原文（151 B，含 `payload.code` 的短样例；完整函数 40 行放不进 128 B 缓冲，见 §2 F1）：
```json
{"v":1,"kind":"task","task_type":"edge_review","from":"deepseek","to":"coordinator","payload":{"code":"x","language":"python","checks":["overflow"]}}
```
回包原文：
```
[mesh] {"kind":"result","status":"rejected","error":"E_UNKNOWN_TYPE","from":"edge-debugging","to":"coordinator"}
[mesh] {"kind":"result","status":"rejected","error":"E_UNKNOWN_TYPE","from":"edge-coding","to":"coordinator"}
```
- **结论：不能做边缘审查。** 固件只认 `team_ping` / `edge_compute` / `query`（`README.md` 的 MVP 表），`edge_review` 被两块板一致拒绝。
- 谁核的：Logos。怎么核：回包 `status` 字段 + 两块板同时拒绝（不是单板故障）；拒绝理由 `E_UNKNOWN_TYPE` 与 schema §8.1「其他 → 不猜」一致，**这一条固件是对的**（P2 没破）。
- 缺什么：`edge_review` 的执行侧根本没有实现（板上没有代码审查器，也没有 SD 卡读 `artifact_ref` 的能力）。

### T2 边缘计算核对（`edge_compute`，泊松 CDF）

派发原文（113 B）：
```json
{"kind":"task","task_type":"edge_compute","from":"deepseek","to":"coordinator","op":"poisson_cdf","n":3,"m":2.5}
```
回包原文：
```
[mesh] {"kind":"result","status":"ok","task_type":"edge_compute","from":"edge-coding","to":"coordinator","unit":"A","ml":0.168,"H1":2.724,"dH":0.006}
[mesh] {"kind":"result","status":"ok","task_type":"edge_compute","from":"edge-debugging","to":"coordinator","unit":"B","ml":0.672,"H1":1.521,"dH":0.000}
```
对照派发（117 B，换 `op` 和输入）：
```json
{"kind":"task","task_type":"edge_compute","from":"deepseek","to":"coordinator","op":"ternary_lorenz","n":99,"m":9.9}
```
```
[mesh] {... "unit":"A","ml":0.162,"H1":2.725,"dH":0.006}
[mesh] {... "unit":"B","ml":0.688,"H1":1.507,"dH":0.000}
```
- **结论：不能做泊松 CDF / Gamma 分位计算。** 板子把任何 `edge_compute` 都当「跑一次 TinyML 推理」，
  `op` 和 `input` **被完全忽略**：换 `op` 和输入后 A 的 `H1` 只从 2.724 变 2.725（TinyML 连续状态），
  根本不是 2.5 的函数。
- 正确值（Logos 用纯 Python 精确算）：`P(X≥3 | m=2.5) = 0.456187`；板子给的 `ml/H1/dH` 里没有任何一个等于它，
  也不是它的单调变换。
- 谁核的：Logos。怎么核：① 两次派发只有 `op`/输入不同，回包形状与量级不变 → `payload` 未被读取；
  ② 与 `radmap` 里精确计算对比（0.456187）。
- 这一条同时是**协议违规**：`op` 不认识应该回 `E_CAP_MISSING`（schema §6.4），它却回 `status:ok` 编了一组数（P2「未知不是默认值」被破）。

### T3 未知类型（`edge_advice`）

```json
{"kind":"task","task_type":"edge_advice","from":"deepseek","to":"coordinator"}
```
```
[mesh] {"kind":"result","status":"rejected","error":"E_UNKNOWN_TYPE","from":"edge-debugging","to":"coordinator"}
[mesh] {"kind":"result","status":"rejected","error":"E_UNKNOWN_TYPE","from":"edge-coding","to":"coordinator"}
```
- **对**：不认识就不做（P2）。但 `error` 是字符串，schema §6.4 要求 `{code,message,where,retryable}` 对象 → 形状不符（不影响判定，只影响电脑侧解析）。

### 汇总表（能力记录）

| # | 任务 | 派了什么 | 它回了什么 | 对错 | 谁核 / 怎么核 | 耗时 | 失败点 |
|---|---|---|---|---|---|---|---|
| T0 | 链路自检 `team_ping` | §0 原文 127 B | 两块板各一条 `status:ok` + `unit` | 对 | Logos：两块都回、`unit` 与 MAC 对应 | RTT 0.87/0.92 s | 无 |
| T1 | 边缘审查 `edge_review` | §1.T1 原文 | `rejected / E_UNKNOWN_TYPE` ×2 | 不能 | Logos：两块板一致拒绝 | 0.6 s 内 | 固件无审查器，且 128 B 装不下任何真函数（见 F1） |
| T2 | 边缘计算 `poisson_cdf` | §1.T2 原文 | `ok` + `ml/H1/dH`（TinyML 状态） | **不能**（且违规：该报 `E_CAP_MISSING`） | Logos：换 op/输入结果不变 + 与精确值 0.456187 对比 | RTT 0.70/0.76 s | 无 `op` 分派；没有数学库任务类型 |
| T3 | 未知类型 `edge_advice` | §1.T3 原文 | `rejected / E_UNKNOWN_TYPE` ×2 | 对（形状不符） | Logos：P2 未破 | 0.9 s 内 | `error` 不是对象 |

## 2. 固件与 `JSON_SCHEMA.md` 的实际差距（都有原始日志）

| # | 差距 | 证据 |
|---|---|---|
| F1 | **串口单行实际只有 128 B（含 `\n`），即 127 个字符**（schema 说 4096 B）。128 B 那条正常；129 B 那条 `[route]` 回声**少了开头的 `{`**（`"kind":"task"...`）却照样执行；再长（151 B）被切成两条，尾巴当「AI 问答」喂给 `json_ai` 并回一段无关 JSON（第一次 151 B 那条：`Q: 3,"m":2.5},"steps":1}}` / `A: {"class":"voice","confidence":0.449999988079071,"decision":"attend"}`） | §1 的 127/128/129 B 三次对照 + 151 B 那条 |
| F2 | **没有 `ack`**：电脑侧只有 `[route]` 回声，schema §2.4 的 `accepted/duplicate/busy` 一概没有 | 全部 5 次派发 |
| F3 | **result 没有信封**：没有 `v`/`msg_id`/`trace_id`/`task_id`/`hop`/`handoff.ball`/`routed_to`/`duration_ms`/`metrics`/`self_check` | 全部回包 |
| F4 | **没有 `guard.token` 校验**：我的消息里没有 `guard` 字段，任务照样执行（schema §4.2 说 token 不匹配 → `E_AUTH`、任务不落地） | 5 次派发全部落地 |
| F5 | **`edge_compute` 不读 `payload`**：`op` 不认识也不报错，直接跑 TinyML | T2 的两次对照 |
| F6 | **`error` 是字符串**不是 `{code,message,where,retryable}` | T1/T3 |
| F7 | **没有 `feedback`、没有 `log`、没有 `seq`**：schema 的 §6/§7 完全未实现（也就没法落 `/sdcard/logs/learn/*.jsonl`） | 全部回包 |
| F8 | 中间人把「不是 JSON 的行」当 AI 问答处理（`Q:`/`A:`），而不是回 `E_BAD_JSON` | 151 B 那条的尾巴 |

## 3. 要让它能干活，缺什么（本工单不改固件，只写需求）

1. **行缓冲 4096 B + 真 `cJSON` 解析**（现在是 128 B + `strstr`）。128 B 连一个函数的签名都装不下，
   这是「边缘审查」做不了的**硬原因**，不是板子算不动。
2. **新 task_type / `op` 分派**：`edge_compute` 的 `payload.op` 要走能力表（`poisson_cdf`、`gamma_upper`），
   不认识就 `E_CAP_MISSING`，不许用 TinyML 顶替。
3. **信封 + `ack` + `feedback`**（F2/F3/F7），否则电脑侧无法判重、无法判断「跑完没有」，只能靠人手看串口。
4. `guard.token`（F4）、`error` 对象（F6）。
5. 审查要真能派：需要 SD 卡 `artifact_ref`（代码 3 KB 起，串口 4096 B 也装不下大文件）。

## 4. 结论（给 Gary 判）

- mini team 目前**只能做两件事**：广播心跳（`team_ping`）和「让两块板各跑一次自己的 TinyML 并报 3 个数」（`edge_compute`）。
- **边缘审查、边缘数学核对都做不到**，且不是「慢」或「不准」，是**没有对应执行路径**（F1/F5）。
- 这次实测最值钱的一条：**`edge_compute` 会对不认识的 `op` 回 `status:ok` + 一组无关的数**（F5）。
  如果电脑侧按 `status:ok` 就采信，会拿到「看起来成功、其实是 TinyML 状态」的假结果——正是 L02「未知不是默认值」要防的。
- 建议 mini team **暂不接 radmap 的任何计算**；等 F1/F5 修好再用（修固件是另一张工单，本轮不动）。

## 5. 原始日志（本文件所有摘录的来源）

探针脚本：`/tmp/logos1007/probe2.py`（自写切帧，不依赖 readline），原始全量：`/tmp/logos1007/raw2.log`。
关键段（未删行，只去掉 mesh 的 wifi 重连噪声）：
```
[  1.53s SEND 113 B] {"kind":"task","task_type":"edge_compute",...,"op":"poisson_cdf","n":3,"m":2.5}
[  1.58s] [route] task -> mesh broadcast: {"kind":"task","task_type":"edge_compute",...}
[  2.23s] [mesh] {... "unit":"A","ml":0.168,"H1":2.724,"dH":0.006}
[  2.29s] [mesh] {... "unit":"B","ml":0.672,"H1":1.521,"dH":0.000}
[  5.59s SEND 117 B] {"kind":"task","task_type":"edge_compute",...,"op":"ternary_lorenz","n":99,"m":9.9}
[  6.37s] [mesh] {... "unit":"A","ml":0.162,"H1":2.725,"dH":0.006}
[  6.42s] [mesh] {... "unit":"B","ml":0.688,"H1":1.507,"dH":0.000}
[  9.60s SEND 127 B] {"kind":"task","task_type":"team_ping",...,"pad":"x"*41}
[ 10.47s] [mesh] {... "unit":"A"}      [ 10.52s] [mesh] {... "unit":"B"}
[ 13.67s SEND 128 B] 同上 pad=42 → 正常 route + 两块回包
[ 17.73s SEND 129 B] 同上 pad=43 → [route] 回声缺开头 "{"，任务仍执行，两块回包
```
