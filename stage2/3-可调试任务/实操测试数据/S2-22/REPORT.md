# S2-22（Logos）初稿回报

## 题数与配比

- 总题数：**28** 份（`task_id` 2201..2228，互不重复），文件成对存在：`v1/<task_id>.json` + `spec/<task_id>.md`。
- 题型配比（按入口函数处理的输入类型）：
  - **整数题 12**：2201 digit_sum、2202 count_bits、2203 gcd、2204 lcm、2205 pow_mod、2206 count_primes_upto、2207 collatz_steps、2208 int_sqrt、2209 digit_reverse、2210 count_divisors、2211 sum_of_squares、2228 count_perfect_squares
  - **字符串题 9**：2212 count_char、2213 reverse_string、2214 is_palindrome、2215 collapse_spaces、2216 longest_word_len、2217 count_upper、2218 caesar_lower、2219 count_substring、2220 run_length_encode
  - **嵌套 list 题 5**：2221 flatten_once、2222 sum_nested、2223 max_depth、2224 transpose、2225 diag_sums
  - **list 输入的 bool/None 题 2**：2226 all_positive（返回 bool）、2227 first_negative（返回 int 或 None）
- **有坑题 17 道**（≥8 要求）：2202、2204、2205、2206、2207、2208、2209、2210、2214、2215、2218、2219、2220、2222、2223、2224、2228。共同点：边界多、off-by-one 容易错，或依赖辅助函数（2204/2206 各 1 个，2228 用 2 个：`_is_square` 再调 `_int_sqrt`）。
- 每题都先写 `spec/<task_id>.md`（一到三句 + 每个参数的类型/长度或取值范围 + 空/重复/首尾空格/负数/零/超长等特殊情形会不会出现），再写 `src` 与 `cases`，`expect` 按 spec 手算；spec 不放进 JSON（JSON 仍是四个键）。

## 每题用例数

| task_id | 题名 | 用例数 |
|---|---|---|
| 2201 | digit_sum | 6 |
| 2202 | count_bits | 6 |
| 2203 | gcd | 6 |
| 2204 | lcm | 7 |
| 2205 | pow_mod | 7 |
| 2206 | count_primes_upto | 8 |
| 2207 | collatz_steps | 6 |
| 2208 | int_sqrt | 7 |
| 2209 | digit_reverse | 7 |
| 2210 | count_divisors | 7 |
| 2211 | sum_of_squares | 6 |
| 2212 | count_char | 6 |
| 2213 | reverse_string | 6 |
| 2214 | is_palindrome | 7 |
| 2215 | collapse_spaces | 6 |
| 2216 | longest_word_len | 6 |
| 2217 | count_upper | 7 |
| 2218 | caesar_lower | 7 |
| 2219 | count_substring | 8 |
| 2220 | run_length_encode | 7 |
| 2221 | flatten_once | 6 |
| 2222 | sum_nested | 6 |
| 2223 | max_depth | 6 |
| 2224 | transpose | 5 |
| 2225 | diag_sums | 6 |
| 2226 | all_positive | 6 |
| 2227 | first_negative | 6 |
| 2228 | count_perfect_squares | 7 |

- 合计 **181** 条用例，单题最少 5 条、最多 8 条（上限 32 条内）。
- 每条用例都盖边界：空输入 / 0 / 负数 / 单元素 / 全相同 / 最后一段（如 2216 最长词在末段、2220 末段收尾、2206 闭区间上端是素数）。

## 冻结时间

- 冻结命令：`shasum -a 256 v1/*.json spec/*.md > MANIFEST-v1.sha256 && date '+%F %T' >> MANIFEST-v1.sha256`
- 冻结时间（MANIFEST 末行）：**2026-11-29 23:09:31**
- MANIFEST 共 57 行 = 28 份 JSON + 28 份 spec + 1 行时间戳；冻结后未再改动 `v1/`、`spec/`。
