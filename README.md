# Tiny Team

Tiny Team is three ESP32 boards that work as a hardware edge team for a multi-agent coding loop on a
Mac. The boards take on small, repetitive edge-code jobs (judging answers, keeping records, running
small checks) so that the AI agents on the computer spend fewer tokens on them.

It is the hardware side of [ARGUS Loop](https://github.com/CharlieHuang2006/argus-loop). The concept
is by Charlie Huang (黄振豪). The code and tests were written by that loop's agents, under his
direction and review.

## The three boards

| board | role | link |
|---|---|---|
| ESP32 (T-Display) | **coordinator**: takes tasks from the Mac, dispatches them, collects results and feedback | Mac ↔ coordinator over USB serial |
| ESP32-S3 N8R8 (unit A) | **edge-coding**: produces small pieces of edge code | coordinator ↔ A over ESP-NOW |
| ESP32-S3 N16R8 (unit B) | **edge-debugging and advice**: reviews that code; has a 64 GB SD card on its OTG port as the team's memory | coordinator ↔ B over ESP-NOW |

The boards talk ESP-NOW unicast on channel 1, encrypted with PMK/LMK. Tasks and results are JSON
frames of at most 240 B. Inside the team there are only three steps: the coordinator dispatches, the
edge boards reply, and the coordinator reports back to the computer. The full rules are in
[`rule.md`](rule.md), in Chinese.

## Measured results

Every figure below has a raw log or summary file in this repository. The test write-ups mark each
result as one of four kinds: on the real boards (实板), offline on the Mac (离线), in a simulated
link (模拟), or not tested (没测).

### Coded edge computing (test series T, 2026-11-28)

This series asked one question: if a computation is split into *k* parts, encoded with redundancy
into *n* parts and spread over the boards, does any *k* of the returned parts rebuild the answer bit
for bit? Details are in [`tests/coded-edge/结论.md`](tests/coded-edge/结论.md).

| what | result | evidence |
|---|---|---|
| Encoding maths (parity(3,2), Vandermonde(4,2) MDS), offline | 200/200 and 200/200 rebuilt bit for bit; 88 unit tests pass | `raw/T-03-offline.txt`, `raw/T-05-unittest.log` |
| Mutation check (matrix inverse forced to identity) | 14 tests turn red | `raw/T-03-mutation2.log` |
| Per-shard computation on the boards | T-02: 23/23 correct; T-06: 18 cases, 0 wrong | `raw/T-02-verify5.log`, `raw/T-06-verify-union.txt` |
| End to end over **ESP-MESH**, real boards | 3 of 95 runs rebuilt, all of them "exactly *k* came back"; **0/95** under the strict rule | `结论.md` §1.4 |

The maths and the code work; the ESP-MESH link did not. The failures were in transport, frame
matching and correlated faults, not in the GF(65521) encoding.

### Switching to ESP-NOW (T-16, 2026-11-29)

| what | result | evidence |
|---|---|---|
| Strict coded runs, both encodings | 10/10 each; single-send median 75 ms (ESP-MESH best after five rounds of fixes: 1/10) | [`rule.md`](rule.md) §6 |
| 600 s heartbeat (`team_ping`) | 121 pings; 100 % reply from both A and B; median reply 29 ms (A) and 38 ms (B); max 46 ms | `tests/coded-edge/raw/T-16-600-c.json` |

ESP-NOW replaced ESP-MESH on 2026-11-29. `mesh.c` stays in the tree as a fallback.

### Project Stage 2: what the team is for

Each subproject has six folders: `idea/`, `运行逻辑/` (how it runs), `框架/` (framework), `code/`,
`实操测试数据/` (raw test data, cited by file:line), and `失败和成功集/` (failure and success cases,
each with its condition, symptom, cause and conclusion).

| subproject | what it does | status |
|---|---|---|
| [`stage2/1-答案盘判卷`](stage2/1-答案盘判卷/) | judges a small coding model's (SLM) outputs against an answer key on SD; the boards compare results, not code, and A and B each judge once | built and tested |
| [`stage2/2-黑盒记录`](stage2/2-黑盒记录/) | black-box recorder: an append-only, hash-chained log of the inputs, outputs and timing of AI agents' work passing through the team | built and tested; 64 GB FAT32 card on B's OTG port, 4 KB round trip matches |
| [`stage2/3-可调试任务`](stage2/3-可调试任务/) | debuggable tasks: work dispatched as a pure function + inputs + expected outputs, run in a sandboxed MicroPython on both boards | built and tested; S2-08: 60/60 reference solutions PASS, 0 of 37 deliberately buggy solutions judged PASS |

## What is in this repository

| path | contents |
|---|---|
| `rule.md` | the team's rules (Chinese) |
| `firmware/coordinator/` | coordinator firmware (ESP-IDF), screen designs, experiments, hardware notes |
| `firmware/edge/core/` | platform-free core: ternary Lorenz, coupling, quantisation, coded operations |
| `firmware/edge/bench/` | edge-board firmware (A and B), host-side tools and tests |
| `tests/coded-edge/` | test series T: protocol, conclusions, Python harness (`coded/`), tools, raw data |
| `tests/edge-review/` | the first edge-coding review test |
| `stage2/` | Project Stage 2, subprojects 1–3 |

### Building

Install ESP-IDF, then:

1. Copy `firmware/*/…/main/s234_keys.example.h` to `s234_keys.h` and fill it with random bytes.
2. Put your own boards' MAC addresses in `espnow_link.h`.
3. Build with `idf.py build`.

The MAC addresses in this repository are placeholders of the form `02:00:00:00:00:0N`.

## What is not here

- **Real keys.** `s234_keys.h` is git-ignored and was never in this repository.
- **Flash backups and dumps.** Full-chip flash backups, SD-card dumps, `.bin` images and build output
  are left out because they can contain credentials.
- **Security work.** The security subproject (Stage 2 №4) and the self-test sender firmware are kept
  private.
- **Machine details.** USB serial numbers, board MAC addresses, local paths and a macOS USB-tree
  dump were replaced or removed. Some case notes still name that dump file.
- **Large outputs.** Files over 1 MB (model caches and similar) are left out.

## Licence and attribution

- Firmware, tools and test code: MIT (`LICENSE-MIT`).
- Documents and test data: CC BY 4.0 (`LICENSE-CC-BY`).
- Per-file licensing is declared in `REUSE.toml`.

Any use, copy or derivative work must credit:

> Tiny Team by Charlie Huang (黄振豪) — https://github.com/CharlieHuang2006/tiny-team — CC BY 4.0 / MIT

Keep [`NOTICE`](NOTICE) in redistributed copies.

---

# 中文简介

**Tiny Team 是什么。** 三块 ESP32 组成的硬件边缘小队，替电脑上的多智能体编码循环接手繁杂但简单的边缘代码任务，省 token。它是 ARGUS Loop 的硬件部分，构思者是黄振豪。三块板分别是：

- **中间人：** ESP32 T-Display，和 Mac 走串口。
- **A 板：** S3 N8R8，产出边缘代码。
- **B 板：** S3 N16R8，审查代码，兼作记忆，OTG 口上插 64 GB SD 卡。

中间人和两块 S3 之间走 ESP-NOW 加密单播。

**实测结果。** 每个数字在仓库里都有原始记录。

- **编码计算：**
  - 离线 200/200，单测 88 条全部通过；
  - 在 ESP-MESH 实板上，严格判定 0/95；
  - 改用 ESP-NOW 后，两种编码各 10/10，单发中位 75 ms；
  - 600 秒心跳 121 次，两块板都 100% 回复。
- **Stage 2 前三个子项目：** 答案盘判卷、黑盒记录、可调试任务，都已实测。

**不包含。** 真实密钥、flash 备份和 dump、安全子项目和自测发送固件、本机信息。
