# S2-28 报告：真小模型写实现 + 判定真假（未上板）

**一句话结论**：Qwen2.5-Coder 0.5B / 1.5B（q4_k_m，llama.cpp，本机 8 GB）各写 208 份，共 416 份原始输出、**0 份为空、0 份 HTTP 失败**；机械 extract 取到 **269** 份 src，judge 判 **SAME 22 / DIFF 91 / SUBSET 18 / INVALID 138**。**两个小模型都写不出可用实现**（269 份里 SAME 只占 8.2%）；INVALID 里 135 份是"没按原题入口名交函数"，附录 A 用它们自己写的函数名重跑 **135/135 仍然 DIFF**，所以 INVALID 不是把对的判掉了。

## 1. 运行方式（一次只开一个 server）

```
MEM-BEFORE   2026-11-30 08:04:40 0.5b free=34%
SERVER-START 2026-11-30 08:04:40 0.5b /opt/homebrew/bin/llama-server -m <SD_CARD>/slm-S2-28/qwen2.5-coder-0.5b-instruct-q4_k_m.gguf -c 12288 -np 2 -ngl 99 -t 4 --host 127.0.0.1 --port 8080 --no-webui
SERVER-STOP  2026-11-30 08:49:47 0.5b pgrep_llama_server=[] free=48%
MEM-BEFORE   2026-11-30 08:50:11 1.5b free=51%
SERVER-START 2026-11-30 08:50:11 1.5b /opt/homebrew/bin/llama-server -m <SD_CARD>/slm-S2-28/qwen2.5-coder-1.5b-instruct-q4_k_m.gguf -c 12288 -np 2 -ngl 99 -t 4 --host 127.0.0.1 --port 8081 --no-webui
SERVER-STOP  2026-11-30 10:53:16 1.5b pgrep_llama_server=[] free=53%
```

- client：`python3 infer_client.py <tag> <port> 2`（workers=2；失败不写 raw）。`cmd.txt` 里 **416** 行 POST，`raw/0.5b` 208 + `raw/1.5b` 208，没有重复、没有空文件。
- 用时（`infer-*.log` 末行原文）：`DONE 0.5b ok=208 fail=0 skipped=0 44.6 min`、`DONE 1.5b ok=208 fail=0 skipped=0 122.3 min`。
- 参数：`n_predict 1024`；k=0 用 `temp 0`，k=1/2/3 用 `temp 0.8 / seed 1,2,3`；`top_k 40 / top_p 0.95 / min_p 0.05 / repeat_penalty 1.0`；`cache_prompt false`。

## 2. 计数表（`report-data.json` + `verdict.jsonl` 逐项核过）

| 模型 | runs | raw 非空 | EXTRACT_FAIL | 取到 src | task_check OK / REJECT | SAME | DIFF | SUBSET | INVALID |
|---|---|---|---|---|---|---|---|---|---|
| 0.5b | 208 | 208 | 71 | 137 | 129 / 8 | 12 | 53 | 11 | 61 |
| 1.5b | 208 | 208 | 76 | 132 | 128 / 4 | 10 | 38 | 7 | 77 |
| 合计 | 416 | 416 | 147 | **269** | 257 / 12 | **22** | **91** | **18** | **138** |

- 每行自洽：`EXTRACT_FAIL + 取到 src = 208`；`task_check OK + REJECT = 取到 src`；`SAME+DIFF+SUBSET+INVALID = 取到 src`；`verdict.jsonl` **269 行 = 可提取份数**（验收要求），`report.py` 的 `n_verdict=269`。
- 另组装 52 题对照（参考实现）`in/29001..29052`，只上板用；`map.jsonl` 468 行 = 模型 416 + 对照 52，`check.txt` 里对照 52 份全 OK；`in/` 共 321 个 JSON、总 cases **2228**。
- EXTRACT_FAIL 是数据不是故障：147 份多数是模板复读/退化重复，整段没有 JSON、更没有 `src`，`extract.py` 按"找不到 src 就是 fail"记。

## 3. task_check REJECT 理由分布（12 条，原文照抄 `check.txt`）

| 理由（原文） | 条数 |
|---|---|
| `src line 1: 'import' is banned (no import, no IO, no introspection, no class)` | 3（28008 / 28073 / 28128） |
| `src line 2: 'eval' is banned (no import, no IO, no introspection, no class)` | 3（28091 / 28093 / 28094） |
| `src line 2: 'open' is banned (no import, no IO, no introspection, no class)` | 1（28123） |
| `src line 2: '/' is float division; use '//' for ints` | 3（28155 / 28158 / 28237） |
| `src line 5: float literal '0.5'; src line 8: float literal '0.5'; src line 8: float literal '0.5'` | 1（28161） |
| `entry: the board calls the first def in src ('_helper'); entry='f' would never run. Rename or reorder.` | 1（28027） |

## 4. judge 判定的组成（`verdict.jsonl`；`judge.py` 判定逻辑一行未改）

- **INVALID 138** = 135「没有定义入口函数 <原题 entry>」+ 3「不能编译」：`28085 0.5b P29 k3 第 8 行 invalid syntax`、`28109 0.5b P39 k3 第 4 行 expected an indented block`、`28236 1.5b P41 k0 第 2 行 expected an indented block`。
- **SUBSET 18**：静态检查命中 MicroPython 子集外的写法（`s[::step]` 带步长切片、`.title()`、`/` 浮点除法、浮点字面量等），但能在 CPython 跑（2011–2014 个输入），按 judge 原逻辑不计入真假。
- 判定口径：`pool/M<task_id>/entry.txt` 用**原题入口名**（见 §7.1 的 build_pool 修正），"模型自己另起函数名"= 交不出原题要求的入口 = INVALID。

## 5. 附录 A：135 份"改名份"按模型自己的函数名重跑（`probe-renamed.jsonl`，不进 verdict）

口径：只换**调用名**（取 `cand.py` 第一个 `def`，板子也是这么找入口），输入与参考输出仍用原题 `cache/<原题 entry>.json`，规则同 `runner.py`（每输入 1 秒、连续 3 次超时停）。

- **135 份全部 DIFF，SAME 0**；每份都跑到底（`n_tried` 中位 2013，最短 2008，没有一份在第 1 个输入就停）。
- 正对照：拿 judge 判 SAME 的 8 份（M28002/28004/28024/28025/28035/28036/28047/28062）走同一段代码，**8/8 返回 SAME**，说明调用与比对本身没错。
- 错法举例：`M28003`（0.5b P01 k2，题是 digit_sum）交的是 sum_even 的实现；`M28006`（P02 k1，题是 max_gap）交的是 count_char；`M28013`（P04 k2）`count_primes_below(-5)` 返回 1（参考 0）。
- 结论：INVALID 这 138 不是"把对的判成了错的"，改名份本身就不对。

## 6. 10 份 DIFF 各一句（见证取自 `report-data.json.diff_samples`）

| task | 题 | 见证 | 参考 | 候选 | 错在哪 |
|---|---|---|---|---|---|
| 28001 | digit_sum | `[10]` | 1 | 10 | 函数体只有 `return abs(n)`，数位求和根本没写 |
| 28005 | max_gap | `[[2,1]]` | 1 | 0 | 相邻差直接相减不取绝对值、不先排序 |
| 28009 | sum_multiples | `[10,0]` | 0 | EXC:ZeroDivisionError | `i % k` 没防 `k=0` |
| 28010 | sum_multiples | `[10,0]` | 0 | EXC:ZeroDivisionError | 同上（seed 2 又犯一次） |
| 28011 | sum_multiples | `[10,0]` | 0 | EXC:ZeroDivisionError | 同上（seed 3 第三次） |
| 28012 | count_primes_below | `[-5]` | 0 | 1 | 素数表写死从 `[2]` 起，`n<2` 不返回 0 |
| 28015 | lcm | `[1,1]` | 1 | EXC:NameError | 用 `math.gcd` 却没有 `import math`（模板也禁 import） |
| 28017 | lcm | `[0,5]` | 0 | None | 函数体只有 `...`，等于空实现 |
| 28018 | second_largest | `[[5,5]]` | None | 5 | 求的是最大值不是第二大；重复最大值应返回 None |
| 28020 | digit_root | `[-123]` | 6 | -123 | 循环条件 `n >= 10`，负数原样返回 |

## 7. 与参考实现的偏差（三处修正都在输入/报表层，judge 判定逻辑未改）

1. **`build_pool.py`：`entry.txt` 写成了模型的函数名**（原代码 `task["entry"]`）。模型爱把函数改名成 `f` / `sum_even` / `count_char`，于是 269 个目录只落到 **60** 个 entry 上，其中 4 个被多题共用（`sum_even` 21 题、`count_char` 45 题、`f` 17 题、`reverse_string` 2 题），另有 11 个 entry 在 `gen/` 里没有参考实现；judge 的同题断言当场崩：
   `pipeline.log:35 AssertionError: 同题 spec 不一致: f`。改为写原题入口 `r["entry_task"]`（脚本 docstring 本来就这么写）。
   修后：**269 个目录 / 52 个 entry / 冲突 0 / 52 个 entry 全都有 `gen/<entry>.py`**。patch：`diff-build_pool.py.patch`，原文件备份 `build_pool.py.before-entryfix`。
2. **`report.py`：静态判定的那批没有 `res/*.json`**（judge 只给 `todo` 里的份跑 runner），第一版只合并出 131 行、`SUBSET` 全被覆盖成跑出来的 SAME/DIFF。改为优先读 judge 自己的 `verdict.jsonl` 副本（judge 跑完 `cp` 成 `judge-verdict.jsonl`），缺失再回退 `res/`：`n_verdict` 269、`SUBSET 18` 恢复，且每行都带 task/model/pid/k。patch：`diff-report.py.patch`。
3. **模板 sha 与"磁盘上现在那份模板"不一致（要说明）**：`prompt.txt` 记的模板 sha256 = `81970759aba83f6e3d61ce1f71c23b17997a131851b2c865cd342268849945c3`，**这 52 段提示实际用的就是它**（逐字复核：把 `prompt/P01.txt` 按 `=== 这道题的 spec ===` 切开，前半段 sha 正是它，spec/visible 部分与源文件逐字相同）。
   磁盘上现在的 `code/prompt/派活模板.md` = `08d734978554468a8d963ed01640057d3e31a9ba9faad99673c6523739cd73aa`，`派活模板-v2.md` = `f4b6b772e25cb9523e753cf3bfc35d27cc1307d5781d347bad6beee61b7c4436`。
   差的是 §2 的 `args` 深度口径：**本次 416 份是按旧口径要的**（"`args` 外面那层列表算一层"、每个参数最多再套 3 层），现模板是新口径（"外层不算层"、`args` 最多 8 项）。验收别拿新模板去复核这批用例的嵌套深度。
4. **`pgrep -f llama-server` 假匹配（08:49 卡住一次）**：`pgrep -f` 会把命令行里带 "llama-server" 字样的 cline 进程也算成 server（现场见 `cmd.txt` 的 `SERVER-STOP … 0.5b pgrep_llama_server=[27205 node … cline …]`，以及紧接着的 `REFUSE 1.5b: llama-server already running`）。现在 `run_server.sh` / `stop_server.sh` / `phase2.sh` 一律用**精确进程名** `pgrep -x llama-server` / `pkill -x llama-server`（`stop_server.sh` 只在 `-x` 杀不掉时才退回 `pkill -9 -f 'llama-server -m <SD_CARD>/slm-S2-28'` 这条带全路径的匹配），08:50 正常起 1.5b，`pgrep -x llama-server` 现在为空。`run_server.sh` 的改动见 `diff-run_server.sh.patch`（改为本机 8 GB 档参数 + 起前查空 + 起前查内存 + 把 MEM-BEFORE/SERVER-START 写进 `cmd.txt`）。
5. **`infer_client.py`** 只加了两件事：失败（HTTP 500/超时/连接错）**不写 raw** 并记 `fail-*.log`；已有非空 raw 直接 skip。patch：`diff-infer_client.py.patch`。

## 8. 复跑

```bash
cd <本目录>
/usr/bin/python3 extract.py        # raw 416 -> extract.jsonl（OK 269 / EXTRACT_FAIL 147）
/usr/bin/python3 assemble.py       # in/ 321 个 JSON（模型 269 + 对照 52）+ map.jsonl
/usr/bin/python3 check_tasks.py    # check.txt（OK 309 / REJECT 12）
/usr/bin/python3 build_pool.py     # pool/ 269 个目录（entry.txt = 原题入口）
/usr/bin/python3 judge.py          # cache/ res/ verdict.jsonl（269 行）
cp verdict.jsonl judge-verdict.jsonl
/usr/bin/python3 report.py         # 覆盖 verdict.jsonl（269 行，带 task/model/pid/k）+ report-data.json
/usr/bin/python3 probe_renamed.py  # 可选：附录 A，probe-renamed.jsonl 135 行
```

`judge.log` 末行 `verdicts: {'INVALID': 138, 'SUBSET': 18, 'SAME': 22, 'DIFF': 91}` 与 `report.py` 的输出逐项相等。

## 9. 验收对照

- 416 份原始输出齐、无空文件、无重复：`raw/0.5b` 208 + `raw/1.5b` 208，`cmd.txt` 416 行 POST，`infer-*.log` 都是 `ok=208 fail=0`。
- extract 机械可复跑：只读 `raw/`，无随机、无时间戳、无网络。**实测复跑一次**：`cp extract.jsonl /tmp/extract.prev && python3 extract.py` → `cmp` 结果 **byte-identical**（`OK 269 EXTRACT_FAIL 147 total 416`）。
- verdict 行数 = 可提取份数：**269 = 269**（`report-data.json:n_verdict`）。
- 家目录没有新 gguf：`find ~ -xdev -name '*.gguf' -newer work-start-resume.marker` → 空（`gguf-newer-home.txt` 只有一行 `SCAN-DONE`）。
- 模型只有 SD 卡那一份、没删：`<SD_CARD>/slm-S2-28/` 里 `qwen2.5-coder-0.5b-instruct-q4_k_m.gguf` 491,400,064 B、`qwen2.5-coder-1.5b-instruct-q4_k_m.gguf` 1,117,320,768 B，`sha256.txt` 212 B。
- 没碰板子和串口：全程无 `cu.*`、无 `build*/`、无 `*.bin/*.elf/*.map` 读写。

