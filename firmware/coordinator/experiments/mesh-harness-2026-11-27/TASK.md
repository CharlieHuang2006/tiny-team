你是我的终端分身。任务：为「硬件 mini-team」设计任务 JSON schema。

## 先读背景
~/.cline/data/workspaces/chat/learning-loop/mini-team/rule.md

## 背景摘要
mini-team 是 3 块 ESP32 组成的边缘执行小队，辅助电脑 agent-team 处理「繁杂但简单的边缘 code 任务」省 token：
- 经典 ESP32 = 中间人（coordinator）：收电脑指令 → 路由给两块 S3 → 汇总回传
- S3 N8R8 = edge-coding：产出边缘代码
- S3 N16R8 = edge-debugging + advice：审查边缘代码 + 给建议

通信：电脑 ↔ 中间人走串口（JSON）；中间人 ↔ S3 走 ESP-MESH。

## 任务：设计完整 JSON schema

1. **task 格式**：电脑底层 coding agent（ATLAS/DeepSeek）→ 中间人 → 路由到 S3
   - 字段建议：task_id, task_type(edge_coding/edge_review/...), payload, priority, deadline, from, route_target
2. **result 格式**：S3 → 中间人 → 电脑
3. **feedback 格式**：S3 对任务的反馈（成败、建议、异常）
4. **log 格式**：运转日志 + 学习记录（成功/失败案例，对齐 learning-loop 的三行标签：输入/动作/判别变量）
5. **路由规则**：中间人怎么按 task_type 路由到哪块 S3

参照 Claude Code 的 subagent harness（角色 + 输入输出约定）和电脑 multiagent 的信箱格式（发件人/ball/EOF 那套）。

## 输出
写到 ~/esp/esp32-ternary-hud/experiments/mesh-harness-2026-11-27/JSON_SCHEMA.md
要求：每个 schema 给 JSON 例子 + 字段说明 + 一个端到端例子（电脑派 edge_coding 任务 → 中间人路由 → S3 执行 → 回传）。

约束：只写这一个文档，不修改任何代码文件。
