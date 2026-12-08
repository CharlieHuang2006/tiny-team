# 插入项目：mini team 编码边缘计算（coded edge computing）全面测试

用户原话（2026-11-28 05:3x）："然后立马临时插入一个项目： 另开一个子文件夹"测试"在mini team底下，全面测试mini team的coded edge computing能力，也就是你尝试让logos把一个task分成几份加上encoded with redundancy,分发给这个mini team里面，"

- 优先级：立即插入，第 10 轮已交付（待 ARGUS 审）后暂停，第 11 轮（event-horizon-code）推迟到本项目结束后。
- 执行链：ARGUS → 意图.md → Gary 写工单（`03-工单/T-01.md` 起，T=插入）→ Logos 执行。
- 产物只放本文件夹；固件改动放 `~/esp/mini-team/` 下对应目录，提交作者 logos。

## 要回答的问题
1. 一个可验证的计算任务（有标准答案，如整数矩阵×向量、批量 CRC/哈希、Lorenz 定步积分）拆成 k 份，加冗余编码成 n 份（n>k，如 (3,2) 奇偶 / MDS / 重复码），经 中间人→ESP-MESH→S3 分发，任意 k 份回来能否还原出**逐位正确**的结果。
2. 掉一块板 / 一块板慢（straggler）/ 一块板回错数（注入翻转）时：能否还原、能否**发现**错数（需 n≥k+2 或校验和才能定位错份）。
3. 代价：编码+分发+解码总耗时 vs 不编码直发 vs Mac 本地算；冗余开销（n/k）；128 B 串口行限制下的分片大小上限。
4. 结论：mini team 现在能不能当可靠的编码计算资源；不能的话卡在哪（固件/链路/算力）。

## 起点（10-07 实测，见 `../边缘coding审议测试/README.md`）
2/3 块板在线；串口一行 128 B；edge_compute 忽略 op、未知 op 回 ok、无 ack。→ 先补最小固件能力（按 op 真算、未知 op 报 E_CAP_MISSING、带 task_id/分片号/校验和回包），否则无法测。这部分和第 14 轮的固件修补重叠，做了算第 14 轮的前置。

## 硬边界
- 用户 2026-11-28 确认："板子都是，他们基于一个esp-mesh network"——usbserial-COORD（中间人 T-Display）、usbmodem-A、usbmodem-B（两块 S3）三块都是 mini team，可用于本测试。旧记忆里"BOARD-B=电脑监视挂件勿动"作废。动任何一块前**先整片备份 flash**，测完恢复原固件；usbmodem-X（若出现）仍不碰。
- 烧写只写 app 分区；新固件出问题退回旧固件。
- 每个结论要能复现：固定种子、记录每次分片的输入/输出/耗时，原始日志进本文件夹。
- 必测边界：k 份恰好回来、少于 k 份、错数一份、两块同时掉、分片超 128 B。

地址：`~/.cline/data/workspaces/chat/learning-loop/mini-team/测试/README.md`
