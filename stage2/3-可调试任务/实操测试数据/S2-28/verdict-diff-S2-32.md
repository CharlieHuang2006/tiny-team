# S2-32 重跑 judge：新旧 verdict 对比

判据文件：`judge.py` sha256 `de4ca677…f11b9`（旧版备份 `judge.v1.py` sha256 `d0305e22…867da`）。
新旧 verdict 各 269 行，行号一一对应（same aid order）。

## 一、judge.py 改在哪几行

| 行 | 内容 |
| --- | --- |
| 23 | `BANNED_ATTRS` 加 `swapcase`、`ljust` |
| 26 | 新增 `STR_RET_METHODS`（返回字符串的方法，喂给类型推断） |
| 195 | 新增 `slice_report`：扫出全部带步长切片，按接收者类型分 `str` / `seq` / `unknown` 三张单子 |
| 217 | `static_check_detail` 只在 `str` 单子上判 SUBSET，返回 `(结论, 三张单子)` |
| 262 | `static_check` 退化成薄包装（旧调用点行为不变） |
| 266 | 新增 `runtime_slice_note`：`unknown` 单子交给 MicroPython unix 模型跑该份全部用例，`NotImplementedError` → SUBSET |

## 二、三条路径各多少份（`slice-paths-S2-32.json`）

| 路径 | 份数 | 份 | 判 |
| --- | --- | --- | --- |
| static `str` | 7 | M28043 M28063 M28099 M28166 M28169 M28243 M28255 | SUBSET |
| static `seq` | 3 | M28039 M28126 M28218 | 不判 SUBSET |
| runtime（`unknown`） | 1 | M28129 | 模型跑 8 用例无 `NotImplementedError` → 不判 SUBSET |
| runtime 判成 SUBSET | 0 | — | — |

## 三、verdict 变了的 6 条

| aid | 模型 | 行号（两个 verdict 文件同号） | 旧 → 新 | 依据（`pool/<aid>/cand.py` 行） | 板上（`S2-29-live.jsonl` 行） |
| --- | --- | --- | --- | --- | --- |
| M28039 | 0.5b | 39 | SUBSET → SAME | 2：`s.split()[::-1]`，接收者是 list | 249–254 全 PASS |
| M28062 | 0.5b | 62 | SAME → SUBSET | 2：`s.swapcase()` | 396–401 全 ERROR |
| M28126 | 0.5b | 126 | SUBSET → DIFF | 2：`matrix[::-1]`，参数是 list | 855–860 FAIL/PASS |
| M28129 | 0.5b | 129 | SUBSET → DIFF | 3、5 的切片在**没被调用的**内层函数里；run 路径 8 用例无报错，结果 `None` → 第 1 个输入就不同 | 877–884 全 FAIL |
| M28185 | 1.5b | 185 | SAME → SUBSET | 2：`s.swapcase()` | 1249–1254 全 ERROR |
| M28218 | 1.5b | 218 | SUBSET → DIFF | 10：`digits[::-1]`，`digits` 是 list | 1492–1499 FAIL/PASS |

其余 263 行结论不变。

## 四、新旧合账并列

| 口径 | DIFF | SUBSET | bug（DIFF+SUBSET） | 抓到 | 漏 | 0.5b | 1.5b |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 旧 `verdict.v1.jsonl` | 91 | 18 | 109 | 104（95.4%） | 28029(29) 28039(39) 28184(184) 28196(196) 28198(198) | 62/64 | 42/45 |
| 新 `verdict.jsonl` | 94 | 16 | 110 | 106（96.4%） | 28029(29) 28184(184) 28196(196) 28198(198) | 63/64 | 43/46 |

- 新总数与 `report-data.json` 的 `by_model` 对得上：0.5b 55+9=64，1.5b 39+7=46。
- 旧数里 28039 是假 bug（板上全 PASS），28126/28129/28218 是假 SUBSET（板上 FAIL/MISMATCH，不是子集缺失）；
  新数把它们归位，28062/28185 这两个真子集违规从 SAME 挪回 SUBSET，净效果 109 → 110、抓到 104 → 106。
- 28039 从漏抓名单消失，是因为它本来就不该算 bug。

## 五、新判 SUBSET 的 16 份 ↔ 板上报错

板上行号指 `S2-29-live.jsonl`。

| task | aid | 依据 | 板上行 | 板上结果 |
| --- | --- | --- | --- | --- |
| 28043 | M28043 | 第 2 行 str 切片 | 273–278 | 全 ERROR |
| 28059 | M28059 | 第 2 行 `.title()` | 377–382 | 全 ERROR |
| 28060 | M28060 | 第 2 行 `.title()` | 383–388 | 全 ERROR |
| 28062 | M28062 | 第 2 行 `.swapcase()` | 396–401 | 全 ERROR |
| 28063 | M28063 | 第 2 行 str 切片 | 402–407 | 全 ERROR |
| 28091 | M28091 | 第 2 行 `eval` | 594–601 | 全 REJECTED（Mac 侧 task_check 拒，没上板） |
| 28093 | M28093 | 第 2 行 `eval` | 610–617 | 全 REJECTED（同上） |
| 28094 | M28094 | 第 2 行 `eval` | 618–625 | 全 REJECTED（同上） |
| 28099 | M28099 | 第 6 行 str 切片 | 658–665 | case3、case7 ERROR；其余 PASS/`RUN_MISMATCH`（负号分支没走到切片） |
| 28161 | M28161 | 第 5 行浮点字面量 | 1092–1098 | 全 REJECTED（Mac 侧 task_check 拒） |
| 28166 | M28166 | 第 3 行 str 切片 | 1126–1131 | 全 ERROR |
| 28169 | M28169 | 第 3 行 str 切片 | 1144–1149 | 全 ERROR |
| 28180 | M28180 | 第 2 行 `.title()` | 1217–1222 | 全 ERROR |
| 28185 | M28185 | 第 2 行 `.swapcase()` | 1249–1254 | 全 ERROR |
| 28243 | M28243 | 第 7 行 str 切片 `s[i:1:-1]` | 1678–1685 | case0 PASS、case1 FAIL、case2–7 ERROR（短串提前 return，走不到切片） |
| 28255 | M28255 | 第 5 行 str 切片 | 1761–1768 | case0 FAIL、case1–7 ERROR |

不一致/需要说明的，逐条：

1. **4 份是 REJECTED 不是 ERROR**（28091/28093/28094/28161）：板没跑，因为 Mac 侧 `task_check` 先拒了（`eval` 内省、浮点字面量）。静态 SUBSET 与 `task_check` 拒同向，不算冲突，但也不能拿板上 ERROR 当证据。
2. **3 份只有部分用例报错**（28099/28243/28255）：切片在条件分支里，短输入/正数输入走不到。静态规则按“代码里有就不行”判，板上按“跑到才崩”算；这两份在 S2-29 里也不是全 PASS，所以抓到/漏的账不受影响。
3. 28243 case1 是 FAIL 而 case2 起才 ERROR：`'()'` 长度 ≤2 提前 return，给的是 `()`，与预期不同；不是子集问题，是这份还另有 bug。

## 六、复现

```bash
cd "…/3-可调试任务/实操测试数据/S2-28"
python3 -m unittest test_judge_subset -v          # 11 绿
JUDGE_PATH=judge.v1.py python3 -m unittest test_judge_subset   # v1 红：4 失败 + 2 错误
python3 judge.py && cp verdict.jsonl judge-verdict.jsonl && python3 report.py
```
