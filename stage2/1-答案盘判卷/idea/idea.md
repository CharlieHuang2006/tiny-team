# 子项目 1：答案盘判卷——协助 SLM coding agent debug、给 SLM 学习信号

## 设想（用户）
用户插入存有标准答案的 U 盘或读卡器，mini team 判断 SLM 产出的正误，用于帮助 SLM 学习。

## ARGUS 依据数据的判断：可行，适合当学习信号
- 板子不读代码，判的是**结果**：SLM 的代码在 Mac 上跑（或用板上已有的运算跑），输出交给板子，板子和盘里的标准答案比对，回"对/错 + 第几个用例错"。
- 证据：插入项目 T 中 strict 误采信 0（`../../../测试/结论.md`、`02-交付/T.md`）；往返中位 75 ms；A/B 两块板各判一遍，能发现某块板自己出错。
- 好处：判卷板和 SLM 物理隔离，SLM 改不了答案，标签更可信。
- 限制：只能判答案库里有的题；判得准不准取决于答案库质量。30 GB 能装大量测试用例和标准输出、已知错误写法、本地项目回归测试，但不是"通用对错库"。

## 存储
N16R8（B）接 SD 卡或 U 盘（S3 支持 SDMMC/SPI 和 USB OTG 大容量存储）。读速约每秒几 MB 到十几 MB，板上内存 8 MB，需要哈希索引，不整库读入。

## 首版范围建议
- 答案条目：`{task_id, case_id, input_hash, expected_output_hash, expected_output(可选)}`。
- 判卷：收 `{task_id, case_id, output}` → 算哈希 → 查索引 → 回 `{verdict, case_id, expected_hash}`；双板各判，结果不一致报 `JUDGE_MISMATCH`。
- 产出：每次判卷一条记录，可直接当 SLM 的 pass/fail 标签。
