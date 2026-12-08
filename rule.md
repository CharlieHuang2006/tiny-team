# mini-team rule（硬件 mini-team 的基础要求）

> 这是「电脑 multiagent」之外的一个**硬件 mini-team**（3 块 ESP32 板子组成的小队）。
> 它辅助电脑 agent-team 处理「繁杂但简单的边缘/末端 code 任务」，省 token。
> ARGUS 和各层 agent（Claude / ATLAS / DeepSeek）都要读这份 rule。

## 一、构造（3 块板子）

| 板子 | 代号 | 角色 |
|---|---|---|
| 经典 ESP32（T-Display） | 中间人（coordinator） | 收用户/电脑 team 指令 → 分派 → 汇总结果+feedback 回传电脑「底层执行者」和「总 coordinator」 |
| ESP32-S3 N8R8 | edge-coding | **产出边缘代码**（接底层 coding agent 的任务） |
| ESP32-S3 N16R8 | edge-debugging + advice | **审查边缘代码** + 给简单想法和建议 |

## 二、工作内容

- **edge-coding（S3 N8R8）**：接取 mac 上 team 底层 code 执行 agent（如 DeepSeek）的任务，产出边缘代码。
- **edge-debugging（S3 N16R8）**：审查边缘代码，给简单想法和建议。
- 两者已有/将有的本地能力：声/音分离、三进制 Lorenz 计算、TinyML 分类（这些是确定性、可复现的，可作边缘计算资源）。

## 三、记忆（64GB SD 卡，装在矩阵上）

SD 卡存四样：
1. **监视记录**（net watcher 的日志）
2. **项目/任务文件**
3. **mini team 运转日志和记录**
4. **学习记录（失败/成功案例）** —— 对齐 learning-loop 的「成功/失败对照存储」规矩

## 四、派任务方式

- 底层 coding agent（**ATLAS / DeepSeek**）把「繁杂但简单的边缘 code 的 coding 和审查」交给 mini team。
- 链路：电脑 →（串口）→ 中间人 →（ESP-NOW）→ 两块 S3 → 结果回传。
- 任务/结果都用 **JSON** 编码（中间人已有 `ai_console_task` + `json_ai` 雏形）。

## 五、安全

- 电脑上的 **net watcher** 除了监视电脑侧网络，还监视 **mini team 内部 code 是否安全、team 是否被侵入**。

## 六、通信

- 电脑 ↔ 中间人：**串口**（先走串口，WiFi 待定）。
- 中间人 ↔ S3：**ESP-NOW**（单播 + PMK/LMK 加密，信道 1；2026-11-29 用户批准，由 ESP-MESH 改来——T-16 实板 strict 两种编码各 10/10、单发中位 75 ms，ESP-MESH 修 5 轮最好 1/10。`mesh.c` 留在树里作回退）。

## 七、与电脑 team 的关系

- 电脑 agent-team 是主 team；mini team 是边缘执行单元。
- 目标：把「电脑 agent-team 浪费 token 注意到的、很细小的边缘和末端 code 任务」卸载到硬件，省钱省 token。

## 八、harness 和 loop（实践中逐步建立）

- mini team **内部不需要长篇讨论**，只走 **3 轮简单审议**；**传信由中间人负责**。
  - 第 1 轮：中间人派任务 → S3 执行
  - 第 2 轮：S3 结果回传 → 中间人汇总
  - 第 3 轮：中间人把结果 + feedback 回传电脑
- 初期参照 Claude Code 等官方关于 loop 和 harness 的资料 + 电脑上 multiagent 的现有设置。
- 最小闭环（待跑通）：电脑发任务 JSON → 中间人路由 → S3 执行 → 结果 JSON 回传 → 写日志。

## 九、双核分工（每块板子）

每块板子都是双核芯片，核分工：

- **核 A = AI**：跑 TinyML / JSON AI（认知、推理、决策）
- **核 B = 已有核心 / 未来子程序**：跑三进制 Lorenz 核心、net watcher 等确定性计算

经典 ESP32 上已在实践：`spk_task`（扬声器）固定 core1，`cosmos` 渲染 + TinyML 在 core0，`ai_console` 固定 core1——这就是「AI 核 / 子程序核」分工的雏形。

## 十、待定/待实现（诚实标注）

- edge-coding 的「产出代码」能力边界：板子无 LLM，暂只能做模板化生成 / 确定性计算 / 规则化审查，真正「写任意代码」待定。
- 电脑 ↔ 中间人是否加 WiFi。
- ESP-NOW 对端表与密钥分配（原 ESP-MESH 拓扑/root 分配作回退参考）。

## 定位（2026-11-28 用户补充）
用户原话："它的定位是帮助训练SLMs和帮助SLMs做debug和边缘工作。"
mini team 服务于小模型（SLM）：① 帮助训练 SLM（例如产出/校验训练样本、跑确定性任务当标准答案）；② 帮 SLM 做 debug（审查 SLM 写的边缘代码）；③ 边缘工作。编码分发（coded edge computing）是这三件事的底层能力，判定"能不能用"按这个定位来。
