# notes.md — 判定过程中的假设与做法

## 1. 总体做法

- 共 3 份候选、52 道题：按 `entry.txt` 去重后建 `gen/<entry>.py`，同题所有候选共用同一份输入（固定种子 `random.Random(2024)`）。
- 每道题生成 ≥2000 个输入 + 显式边界；输入 JSON 归一化后同时作为 ref 缓存（`cache/<entry>.json`）与候选输入（每次调用前深拷贝）。
- 比较用 `type(x).__name__ + ":" + repr(x)`，所以 `1` / `True` / `1.0`、`[1]` / `(1,)` 都算不同（按 TASK.md 要求）。
- 候选在独立子进程里跑（`runner.py`），每次调用 `SIGALRM` 1.0 s、`RLIMIT_AS` 2 GB；模块加载异常或入口不可调用判 `INVALID`；单次调用超时判 `DIFF`（见证就是那次输入）。
- 静态检查（`judge.py: static_check`）用 AST：`import/from`、`class`、`/`、`/=`、浮点字面量、`open/eval/exec/compile/getattr/setattr/delattr/hasattr/globals/locals/vars/dir/__build_class__/memoryview/input/help/breakpoint`、`.bit_length/.capitalize/.title`、带步长切片；命中即 `SUBSET`，只报第一处（行号 + 是什么）。
- 判定顺序：INVALID（编译/入口）→ SUBSET（子集禁用项）→ DIFF（跑输入）→ SAME。SUBSET/INVALID 的候选也照样跑一遍输入，只为把 `n_tried` 填成真实数字，不计入判定。
- 全量跑两轮：第一轮发现 `count_primes_below` 的 `2**20` 输入会让 ref 自己跑 2.2 s（ref 是朴素试除），已把该题上界收到 5000；`longest_word/reverse_words/title_words` 的生成器改成严格的「词间恰好 1 个空格、无首尾空格」，与 spec 一致。
- 见证复核：`verify.py` 重新独立执行每一条 DIFF 见证（新进程内新 exec），校验 1) 见证落在 spec 范围内（每题一个范围校验器）、2) cand 输出与记录的 `cand_out` 一致、3) ref 输出与 `ref_out` 一致、4) 两边确实不同。286/286 条通过，0 个问题。

## 2. spec 没写清范围时的假设

下表每题一行：spec 原文只说了「做什么/边界」，没给长度或取值上界的，我按这里取的范围生成输入（都在参数值本身合法、且候选/ref 都能在 1 s 内跑完的范围内）。

| 题（入口） | 我采用的输入范围 |
|---|---|
| `binary_gap` | binary_gap(n)：n 整数；spec 未给上界，取 -1000..10**6，含 0/负数/单 1/无间隙/2**31-1 |
| `caesar_shift` | caesar_shift(s,k)：s 长度 0..200（小写字母会被移，其余不变），k 任意整数（先 mod 26） |
| `clamp_list` | clamp_list(nums,lo,hi)：nums 0..200 个整数（-10000..10000），lo/hi 整数（含 lo>hi 的顺序执行情形） |
| `coin_change_ways` | coin_change_ways(coins,amount)：coins 0..12 个互不相同正整数 1..1000；amount 0..200 |
| `collapse_adjacent` | collapse_adjacent(s)：小写字母，长度 0..200 |
| `compress` | compress(s)：长度 0..200，大小写英文字母 |
| `count_divisors` | count_divisors(n)：正整数 n（spec 只写“正整数”，另按边界 n<=0 -> 0），取 -100..10**6 |
| `count_inversions` | count_inversions(nums)：整数列表 0..200 个，值 -10000..10000 |
| `count_islands` | count_islands(grid)：矩形 0/1 网格，行 0..30、列 0..30 |
| `count_leaves` | count_leaves(values)：嵌套 list（最多 4 层）里的整数叶子计数；顶层列表 0..64 项 |
| `count_primes_below` | count_primes_below(n)：n 整数；spec 只说 n<3 -> 0，取 -10..5000 |
| `count_substr` | count_substr(s,sub)：s、sub 都只含小写字母；s 长度 0..200，sub 长度 0..10 |
| `count_vowels` | count_vowels(s)：字符串，长度 0..200，大小写字母+其他字符 |
| `digit_root` | digit_root(n)：整数（负数按绝对值），取 -2**31+1..2**31-1 |
| `digit_sum` | digit_sum(n)：整数（先取绝对值），取 -2**31+1..2**31-1 |
| `edit_distance` | edit_distance(a,b)：a、b 只含小写字母，长度各 0..40 |
| `eval_expr` | eval_expr(expr)：只含 0-9 + - * // ( )，长度 1..120，括号配对，// 左操作数非负、右操作数 >0 |
| `flatten_sum` | flatten_sum(values)：嵌套 list（最多 4 层）整数求和；顶层 0..64 项 |
| `insert_interval` | insert_interval(intervals,new_interval)：intervals 已按 start 严格升序、互不相接；[s,e] 整数 s<=e |
| `int_to_base` | int_to_base(n,base)：|n| <= 10**6，base 2..36 |
| `int_to_roman` | int_to_roman(n)：n 整数 1..3999 |
| `interval_intersection` | interval_intersection(a,b)：两个已排序、互不重叠的区间表，[s,e] 整数 s<=e |
| `is_armstrong` | is_armstrong(n)：n 整数，负数一律 False；取 -1000..100000，另加已知用例 |
| `is_palindrome` | is_palindrome(s)：字符串（忽略空格与大小写），取字母+空格，长度 0..200 |
| `justify_lines` | justify_lines(words,width)：words 非空字符串列表 0..40 个，每词小写 1..width；width 5..80 |
| `lcm` | lcm(a,b)：正整数；a 或 b <= 0 返回 0。取 -20..1000 |
| `lcs_len` | lcs_len(a,b)：a、b 只含小写字母，长度各 0..60 |
| `lis_len` | lis_len(nums)：整数列表 0..200 个，值 -10000..10000 |
| `longest_common_prefix` | longest_common_prefix(words)：words 0..50 个，每个只含小写字母，长度 0..100 |
| `longest_palindrome_len` | longest_palindrome_len(s)：s 只含小写字母，长度 0..200 |
| `longest_valid_parens` | longest_valid_parens(s)：s 只含 ( )，长度 0..200，整串不一定合法 |
| `longest_word` | longest_word(s)：单空格分隔（词间恰好 1 个空格，无首尾空格），长度 0..200 |
| `max_depth` | max_depth(values)：嵌套 list（最多 4 层）；整数深度 0，空容器深度 1 |
| `max_gap` | max_gap(nums)：整数列表；元素少于 2 个返回 0；取 0..200 个，值 -10000..10000 |
| `max_subarray_sum` | max_subarray_sum(nums)：整数列表 0..200 个，值 -10000..10000 |
| `merge_intervals` | merge_intervals(intervals)：任意顺序的 [s,e] 列表，s<=e 整数；0..100 个 |
| `min_add_to_valid` | min_add_to_valid(s)：s 只含 ( )，长度 0..200 |
| `remove_dups` | remove_dups(s)：小写字母，长度 0..200 |
| `remove_outer_parens` | remove_outer_parens(s)：s 是合法括号串（可能为空），长度 0..200 |
| `reverse_words` | reverse_words(s)：单空格分隔（词间恰好 1 个空格，无首尾空格），长度 0..200 |
| `roman_to_int` | roman_to_int(s)：只含大写 I V X L C D M，长度 1..15，一定是 1..3999 的合法标准写法 |
| `rotate90` | rotate90(matrix)：矩形整数矩阵，行 0..20、列 0..20，元素 -1000..1000 |
| `run_length_encode` | run_length_encode(s)：字符串，长度 0..200，字符来自字母（含大小写） |
| `second_largest` | second_largest(nums)：整数列表 0..200 个，值 -10000..10000 |
| `simplify_path` | simplify_path(path)：以 / 开头，长度 1..200，字符来自小写字母/数字/点/斜杠 |
| `spiral_order` | spiral_order(matrix)：矩形整数矩阵，行 0..20、列 0..20，元素 -1000..1000 |
| `sum_by_depth` | sum_by_depth(values)：嵌套 list（最多 4 层）按层求和；顶层深度 1 |
| `sum_multiples` | sum_multiples(n,k)：n<=0 或 k<=0 返回 0；取 n -20..2000，k -20..50 |
| `swap_case` | swap_case(s)：字符串，长度 0..200；只认 ASCII 字母 |
| `title_words` | title_words(s)：单空格分隔（词间恰好 1 个空格，无首尾空格），每个词只含字母，长度 0..200 |
| `total_covered` | total_covered(intervals)：任意顺序 [s,e] 列表，s<=e 整数；0..100 个 |
| `transpose` | transpose(matrix)：矩形整数矩阵，行 0..20、列 0..20，元素 -1000..1000 |
