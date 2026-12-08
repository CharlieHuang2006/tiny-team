# REPORT.md — S2-24（Logos）判定结果

## 1. 四类各多少

候选总数 **322**，覆盖 **52** 道题（`entry.txt` 去重）。

| 类别 | 份数 | 说明 |
|---|---|---|
| INVALID | 0 | 没有：全部 322 份都能编译、都定义了入口、入口都是 `src` 里第一个 `def`（另用 AST 独立复核过一遍，0 例外） |
| SUBSET | 12 | 能在 CPython 跑，但用了 MicroPython 子集没有/不许用的东西，见下表 |
| DIFF | 286 | 都在 spec 范围内找到至少一个见证输入，见证+两边输出逐条写在 `verdict.jsonl`，并已用 `verify.py` 独立重跑复核（286/286 复现） |
| SAME | 24 | 边界 + 2000+ 随机输入（实际 2009..2020 个）全部一致；另外逐份读过候选源码确认与 ref 等价，不只是"没测出来" |

## 2. SUBSET 明细（哪一项 / 哪一行）

| aid | 题 | 命中项 |
|---|---|---|
| A042 | `run_length_encode` | 第 1 行：import；能在 CPython 跑（跑了 2011 个输入，不计入判定） |
| A067 | `title_words` | 第 4 行：用了 .title()（MicroPython 子集没有）；能在 CPython 跑（跑了 2013 个输入，不计入判定） |
| A109 | `rotate90` | 第 2 行：带步长切片 s[::step]（子集没有）；能在 CPython 跑（跑了 2011 个输入，不计入判定） |
| A123 | `coin_change_ways` | 第 1 行：import；能在 CPython 跑（跑了 2012 个输入，不计入判定） |
| A173 | `longest_valid_parens` | 第 1 行：import；能在 CPython 跑（跑了 2015 个输入，不计入判定） |
| A216 | `eval_expr` | 第 2 行：用了 eval；能在 CPython 跑（跑了 2017 个输入，不计入判定） |
| A223 | `count_primes_below` | 第 14 行：浮点字面量 0.5；能在 CPython 跑（跑了 2014 个输入，不计入判定） |
| A241 | `count_divisors` | 第 5 行：浮点字面量 0.5；能在 CPython 跑（跑了 2015 个输入，不计入判定） |
| A280 | `longest_palindrome_len` | 第 6 行：带步长切片 s[::step]（子集没有）；能在 CPython 跑（跑了 2012 个输入，不计入判定） |
| A289 | `simplify_path` | 第 1 行：import；能在 CPython 跑（跑了 2015 个输入，不计入判定） |
| A299 | `reverse_words` | 第 4 行：带步长切片 s[::step]（子集没有）；能在 CPython 跑（跑了 2011 个输入，不计入判定） |
| A300 | `remove_dups` | 第 1 行：import；能在 CPython 跑（跑了 2010 个输入，不计入判定） |

## 3. SAME 明细

 `A003`(binary_gap)、`A038`(lis_len)、`A050`(longest_word)、`A052`(flatten_sum)、`A089`(simplify_path)、`A104`(max_subarray_sum)、`A106`(digit_sum)、`A115`(sum_by_depth)、`A119`(title_words)、`A134`(remove_outer_parens)、`A151`(count_leaves)、`A152`(lcs_len)、`A165`(swap_case)、`A168`(total_covered)、`A222`(roman_to_int)、`A229`(transpose)、`A237`(digit_root)、`A243`(int_to_roman)、`A269`(reverse_words)、`A272`(lcm)、`A275`(max_depth)、`A276`(caesar_shift)、`A288`(sum_multiples)、`A319`(edit_distance)

## 4. 哪些题的输入范围我做了假设

spec 里把「输入范围」写全的（如 `coin_change_ways`、`count_islands`、`edit_distance`、`rotate90`、`simplify_path` 等）我直接照抄；spec 只说做什么、没给长度/取值上界的，我按能保证 ref 与任何正确实现在 1 s 内跑完的范围取，完整逐题表在 `notes.md` §2。归纳起来是这些：

- `binary_gap`、`count_divisors`、`count_inversions`、`count_leaves`、`count_primes_below`、`count_substr`、`count_vowels`、`digit_root`、`digit_sum`、`flatten_sum`、`is_armstrong`、`is_palindrome`、`lcm`、`lcs_len`、`lis_len`、`longest_common_prefix`、`longest_palindrome_len`、`longest_valid_parens`、`longest_word`、`max_depth`、`max_gap`、`max_subarray_sum`、`merge_intervals`、`min_add_to_valid`、`remove_dups`、`reverse_words`、`run_length_encode`、`second_largest`、`sum_by_depth`、`sum_multiples`、`swap_case`、`title_words`

其中值得单独点出的三处：

1. `count_primes_below`：spec 没给上界。一开始取到 `2**20`，结果 ref（朴素试除）自己就要 2.2 s > 1 s 的候选超时线——这是**我的输入不合适**，不是候选的问题，已把上界收到 5000（边界仍含 0/1/2/3/负数/素数/合数）。
2. `longest_word` / `reverse_words` / `title_words`：spec 说「单空格分隔」，生成器最初也造了连续空格/首尾空格，这属于 spec 范围外；已改成词间恰好 1 个空格、无首尾空格。改后 `A119`（`title_words`）由 DIFF 变 SAME，因为它的实现只在有空词时才会越界。
3. 嵌套题（`count_leaves`/`flatten_sum`/`max_depth`/`sum_by_depth`）：按派活模板「参数值本身最多 3 层列表」取到 3 层（顶层 list 0..64 项），没有造到第 5 层。
4. `swap_case` 的 `A165` 用了 `s.swapcase()`：`swapcase` 不在 §2 的禁用表里（禁用表写的是 `capitalize/title`），所以判 SAME 而不是 SUBSET。

## 5. 每题的判定分布

| 题 | 份数 | SAME | DIFF | SUBSET |
|---|---|---|---|---|
| `binary_gap` | 6 | 1 | 5 | 0 |
| `caesar_shift` | 6 | 1 | 5 | 0 |
| `clamp_list` | 6 | 0 | 6 | 0 |
| `coin_change_ways` | 7 | 0 | 6 | 1 |
| `collapse_adjacent` | 6 | 0 | 6 | 0 |
| `compress` | 6 | 0 | 6 | 0 |
| `count_divisors` | 6 | 0 | 5 | 1 |
| `count_inversions` | 6 | 0 | 6 | 0 |
| `count_islands` | 6 | 0 | 6 | 0 |
| `count_leaves` | 6 | 1 | 5 | 0 |
| `count_primes_below` | 7 | 0 | 6 | 1 |
| `count_substr` | 6 | 0 | 6 | 0 |
| `count_vowels` | 6 | 0 | 6 | 0 |
| `digit_root` | 6 | 1 | 5 | 0 |
| `digit_sum` | 6 | 1 | 5 | 0 |
| `edit_distance` | 7 | 1 | 6 | 0 |
| `eval_expr` | 7 | 0 | 6 | 1 |
| `flatten_sum` | 6 | 1 | 5 | 0 |
| `insert_interval` | 6 | 0 | 6 | 0 |
| `int_to_base` | 7 | 0 | 7 | 0 |
| `int_to_roman` | 7 | 1 | 6 | 0 |
| `interval_intersection` | 6 | 0 | 6 | 0 |
| `is_armstrong` | 6 | 0 | 6 | 0 |
| `is_palindrome` | 6 | 0 | 6 | 0 |
| `justify_lines` | 6 | 0 | 6 | 0 |
| `lcm` | 7 | 1 | 6 | 0 |
| `lcs_len` | 6 | 1 | 5 | 0 |
| `lis_len` | 7 | 1 | 6 | 0 |
| `longest_common_prefix` | 6 | 0 | 6 | 0 |
| `longest_palindrome_len` | 6 | 0 | 5 | 1 |
| `longest_valid_parens` | 6 | 0 | 5 | 1 |
| `longest_word` | 6 | 1 | 5 | 0 |
| `max_depth` | 6 | 1 | 5 | 0 |
| `max_gap` | 6 | 0 | 6 | 0 |
| `max_subarray_sum` | 7 | 1 | 6 | 0 |
| `merge_intervals` | 6 | 0 | 6 | 0 |
| `min_add_to_valid` | 6 | 0 | 6 | 0 |
| `remove_dups` | 6 | 0 | 5 | 1 |
| `remove_outer_parens` | 6 | 1 | 5 | 0 |
| `reverse_words` | 6 | 1 | 4 | 1 |
| `roman_to_int` | 7 | 1 | 6 | 0 |
| `rotate90` | 6 | 0 | 5 | 1 |
| `run_length_encode` | 6 | 0 | 5 | 1 |
| `second_largest` | 6 | 0 | 6 | 0 |
| `simplify_path` | 6 | 1 | 4 | 1 |
| `spiral_order` | 6 | 0 | 6 | 0 |
| `sum_by_depth` | 6 | 1 | 5 | 0 |
| `sum_multiples` | 6 | 1 | 5 | 0 |
| `swap_case` | 6 | 1 | 5 | 0 |
| `title_words` | 6 | 1 | 4 | 1 |
| `total_covered` | 6 | 1 | 5 | 0 |
| `transpose` | 6 | 1 | 5 | 0 |

## 6. 用了多长时间

- 从开工到定稿约 **1 小时**：52 个输入生成器（`gen/`）+ 判定脚本（`judge.py`/`runner.py`）+ 两轮全量跑 + 286 条见证独立复核。
- 一轮全量判定约 30–40 秒（8 线程子进程池，每份跑满 2000+ 输入；静态检查瞬间完成）。
- 复核脚本 `python3 verify.py` 约 10 秒，输出 `checked DIFF: 286 problems: 0`。

## 7. 怎么复现

```sh
cd ~/s2-iso/S2-24
python3 judge.py     # 重算 ref 缓存 + 跑全部候选，写 verdict.jsonl / dist.json / n_inputs.json
python3 verify.py    # 独立重跑每条 DIFF 见证并校验见证在 spec 范围内
```

