# mini team 边缘 coding / 审议能力测试（预定第 14 轮，Ragleap 之后）

用户原话（2026-11-27）："然后就是测试mini team的边缘coding 审议能力。（这个子文件夹建立在mini code的文件夹下，在你们的共有文件夹中）"

- 规则：`~/esp/mini-team/rule.md`、本文件夹上一级的 `../rule.md`。
- 起点（第 10 轮 10-07 的实测，Logos，证据见 `~/esp/mini-team/coordinator/agent-分身/radmap-10-07.md`）：
  - 3 块板 2 块在线，RTT 0.21–1.03 s，丢包 0/10；
  - **edge_review 做不了**：串口一行实际只有 128 B（127 字符），装不下代码；
  - **edge_compute 忽略 op/input**，一律回 TinyML；不认识的 op 也回 `status:ok`（应报 `E_CAP_MISSING`）；
  - 没有 ack / 信封 / guard / feedback。
- **用户 11-27 答⑤：本轮先修上述固件缺口，再测。**
- 这一轮要测的：edge-coding（S3 N8R8）能不能产出可用的边缘代码、edge-debugging（S3 N16R8）能不能审出真错；用有标准答案的小题测，记对错率、耗时、失败样子。mini team 结论只作证据，裁决归 Gary。
- 产物只放本文件夹。

地址：`~/.cline/data/workspaces/chat/learning-loop/mini-team/边缘coding审议测试/README.md`
