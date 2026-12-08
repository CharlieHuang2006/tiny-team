# coded/ — Mac 侧编码分发器（T-03）

一个任务（矩阵乘向量，或 CRC32）拆成 k 块、编码成 n 份分片，经中间人串口 →
ESP-MESH → S3（以及中间人本地 worker）分发，收回任意 k 份解码，与 Mac 本地
算的答案**逐位**比对。只用 python3 标准库，不碰固件。

## 文件

| 文件 | 作用 |
|------|------|
| `codec.py` | GF(65521) 上的编码：`generator("parity",3,2)`、`generator("vandermonde",n,k)`、`generator("repeat",n,1)`；`decode_consistent` 对**每一个** k-子集解码并要求结果一致 |
| `tasks.py` | 任务生成（固定种子）、请求行拼装（含 `to`/`f`/`d`/`y`）、答案核对、行预算 `max_block_rows()` |
| `dispatch.py` | 串口会话（白名单端口 + 板子 MAC）、`collect()` 校验每份回包（id/分片号/状态/宽度/CRC16）、`run_coded_mv`/`run_direct_mv`/`run_crc_repetition`、`Recorder`（每份回包一行 JSONL） |
| `bench.py` | 正常路径基准：编码分发（恰好 k 份 / 全部 n 份）、不编码直发、Mac 本地 |
| `faults.py` | 异常路径：用固件自己的故障注入（`f`/`d`/`y`）驱动 8 个 mv 场景 + 3 个 crc 场景 |
| `simlink.py` | 模拟链路：虚拟时钟 + 两套参数（`IDEAL` 全部落地；`MEASURED` 按 T-10 6 s 窗口的 **7/30 落地 + 4/30 迟到**） |
| `matrix.py` | 故障矩阵 F1–F9/F9a + 变异 M1，两套链路 × 两种编码 × 10 次/格；`--policy strict`（默认）或 `accept_k` |
| `tests/` | 离线全绿：编码、`collect` 的拒收规则、两个驱动的端到端（`FakeMesh` 模拟两块 S3） |

## 跑法

```bash
# 离线（不碰硬件）
python3 -m unittest discover -s coded/tests -q

# 实板：正常路径基准（≥10 次）
python3 coded/bench.py --task mv --encoding parity --n 3 --k 2 --runs 10 --runs-all 3 \
    --out raw/T-03-parity-<seed>.jsonl --summary raw/T-03-parity-<seed>-summary.json
python3 coded/bench.py --task mv --encoding vandermonde --n 4 --k 2 --runs 10 --runs-all 3 ...
python3 coded/bench.py --task crc --encoding repeat --n 3 --k 1 --runs 10 ...

# 实板：异常路径（协议自带故障注入，Mac 侧不改数据）
python3 coded/faults.py --runs 3 --out raw/T-03-faults.jsonl \
    --summary raw/T-03-faults-summary.json
```

## 逻辑分片 vs 物理副本

中间人把一条分片请求**广播**给两块 S3，两块都算、都回包，所以

* 逻辑分片 = 编出来的 n 份（n 条请求）；
* 物理副本 = 实际算了多少次（广播 ⇒ 每份 ~2 次，`to":"coordinator"` ⇒ 本地 1 次）。

`copies`/`physical_copies` 分开记，报告里也分开写：同一块板算出来的两份**不是**
两个独立故障源，`(4,2)` 的 8 份物理副本里有 4 份必然与别人同板。
真实板子只有 3 个物理 worker（中间人本地 + S3 A + S3 B），所以 (3,2) 才可能
全物理独立。

## 行上限

一条请求 = `{"t":"cc","i":…,"o":"mv","r":…,"w":…,"n":…,"M":"<4 hex/格>","v":"<4 hex/格>"}`

* 固件硬约束 `w*n <= 64`（`coded_op.h` 的 `CO_MAX_CELLS`）；
* 串口行上限 **254 B**（`测试/协议.md`，T-02 实测：254 回、255 不回）；
* `to":"coordinator"` 多 20 B。

`tasks.line_bytes(w, vec_len, to_local)` 就是这条式子，
`tasks.max_block_rows(vec_len, to_local)` 取两者都允许的最大 w（vec_len=4 时
w=10，本地路由时更小）。

## 实板上网不稳定的处理（2026-11-28 实测）

三块板（中间人 root + S3 A + S3 B）的 mesh 会自己散架，和编码路径无关：

* 中间人每 ~2.9 s 打一次 `[wifi]disconnected reason:201()`（NO_AP_FOUND，
  它还在找不存在的路由器），`continuous:N/max:12` 一路往上数；
* 子板上行 `[WND-RX] ... 1200 ms timeout`，`timeout_count` 单调涨，
  `[SCAN] ... root:0 [weak]` / `[FAIL][1]root:0`，然后子板的 reporter 循环
  不再打 `unit A t=… tick`（卡在 mesh 收发里）；
* root 侧照样打 `[route] cc -> mesh broadcast`，但子板已经收不到，
  于是 `copies=0`——发送成功不等于送到。

实测可用的窗口是**子板 associate 之后的那 ~20 s**（例：07:06:48–07:07:04
有回包，07:07:12 起全丢），再往后要重新复位才能恢复，而且复位顺序有讲究：
**先 root、隔 3 s 再两个孩子**；反过来（先孩子后 root）子板会停在
`[WND-RX] timeout` 里出不来。

所以基准有两种跑法：

* `bench.py --child-ports … --reboot-every N --reboot-drain 25`
  ——一个会话里每 N 次跑前脉冲子板复位（不碰 root）；
* `tools/t03_run.py --batches … --runs-per-batch … --settle 30`
  ——整盘复位（root 先、孩子后）+ 等 `--settle` 再跑一批，每次的 id 段往前
  挪 `--id-step`，最后把各批 JSONL 合并成一份。

`tools/t06_attr.py` 把探针日志里每条回包归到它回答的那次请求上，
用来看"哪次请求没回、回的来自哪块板"；`tools/t03_run.py` 的合并文件 +
`raw/T-03-*-driver.log` 就是复现这两个脚本的证据。

## 策略：恰好 k 份怎么处理（T-12，Gary 裁决）

MDS 保证"任意 k 份可解"，但这只是数学；**只拿到 k 份就把它当结果**是产品策略，
而且这时没有任何交叉核验——一份"自洽的错数"（F6）看不出来。

* 默认 `policy="strict"`（`dispatch.run_coded_mv`、`matrix.decide`、`matrix.py` 的 CLI）：
  恰好 k 份（`crosschecks==1`）一律**拒不回答**——`dispatch.Unverified`（`CannotReconstruct`
  子类），结果里 `status="unverified"`、`ok=False`；矩阵里 `outcome="refused_unverified"`。
* `policy="accept_k"`：显式打开才保留旧行为（`status="accepted_k"`）。它存在的理由是
  留一张对照表，不是可随便用的开关：`T-04` 实测链路在它下面出现过 3 次误采信，
  全在 F6@恰好 k。
* 注意 `ok` 是拿**参考答案**对出来的（只有测试有），所以出货判定不能靠 `ok`，
  只能靠"有没有 k+1 份以上能交叉核验"。

落地率同理按**诚实口径**：`simlink.MEASURED` 用 6 s 窗口内的 7/30，而不是把 4 条
迟到的回包也算成落地（11/30）；迟到要么单独建模成"6 s 内永不投递"，要么明确丢弃，
不编一个延迟数。

## 已知限制（报告里明写，不藏）

k 份恰好回来时，MDS 无法判断其中一份是不是错的：没有第 k+1 份就没有交叉校验。
`decode_consistent` 在 >k 份时对**所有** k-子集解码并要求一致，不一致就
`InconsistentShards` 拒绝回答；n=k 时它记录 `crosscheck_note`（"a wrong shard
is undetectable here"），`faults.py` 还专门留了 `self-consistent-wrong-f2-minimum`
一例，只有真的被接受（`matches_truth=False`）才算"符合预期"，把这条限制钉在证据里。
