# mini-team（硬件 multiagent 无线网络）

三块板子组成的**硬件 mini-team**——把电脑 agent-team 上「繁杂但简单的边缘 code 任务」卸载到硬件执行。

## 目录结构

```
mini-team/
├── coordinator/        # 中间人（经典 ESP32 T-Display，ESP-MESH root）
│   ├── firmware/       #   固件：可视化 + 声波自然计算 + TinyML + mesh root + harness 转发
│   ├── experiments/    #   实验数据（含 mesh-harness：组网 + JSON_SCHEMA + 成功/失败案例）
│   ├── designs/        #   屏幕设计版本
│   ├── docs/           #   硬件档案 + 屏幕成功/失败案例
│   └── agent-分身/     #   终端分身产出（THINKING/RESULTS）
│
├── edge/               # 两块 S3（edge-coding N8R8 + edge-debugging N16R8）
│   ├── core/           #   三进制 Lorenz 核心（platform-free：chaos/ternary/couple/tri_quant/watch）
│   └── bench/          #   S3 固件（双板 UART 耦合 + mesh child + TinyML）
│       └── main/       #     bench_main.c + mesh.c + tinyml.c + handle_mesh_task
│
└── rule.md             # mini-team 规则（同步自 learning-loop/mini-team/rule.md）
```

## 三块板子

| 板子 | 角色 | mesh 角色 | 串口 |
|---|---|---|---|
| 经典 ESP32 T-Display | 中间人 coordinator | root（layer 1） | `/dev/cu.usbserial-COORD` |
| S3 N8R8 | edge-coding | child | `/dev/cu.usbmodem-A` |
| S3 N16R8 | edge-debugging | child | `/dev/cu.usbmodem-B` |

## harness（任务协议）

- 完整协议：`coordinator/experiments/mesh-harness-2026-11-27/JSON_SCHEMA.md`
- 成功/失败案例：`coordinator/experiments/mesh-harness-2026-11-27/mesh-root-debug.md`
- MVP task_type：`team_ping`（心跳）/ `edge_compute`（TinyML 推理）/ `query`（Lorenz 吞吐）

## 编译烧写

- 中间人：`cd coordinator/firmware && idf.py build && idf.py -p /dev/cu.usbserial-COORD flash`
- S3 N8R8：`cd edge/bench && idf.py -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.couple;sdkconfig.defaults.mesh" -B build-mesh build`
- S3 N16R8：`cd edge/bench && idf.py -B build-mesh-n16 -DSDKCONFIG=build-mesh-n16/sdkconfig -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.n16;sdkconfig.defaults.couple;sdkconfig.defaults.mesh" build`

> 注意：edge/bench 的 build 目录未归档（编译产物可重建）；`edge/core` 是 `~/esp/chaos_slice/main/` 核心的副本（chaos_slice 主项目仍在用原处）。
