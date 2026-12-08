# 1411 insert_interval

- 函数：insert_interval(intervals, new_interval)
- 做什么：把区间 new_interval 插入到已排序的区间表 intervals 中，必要时合并，返回结果表。
- 输入范围：intervals 每个元素是长度 2 的 list [start, end]，整数且 start <= end；保证 intervals 已按 start 严格升序排列，且相邻区间互不相接也不重叠（即前一个 end < 后一个 start）。new_interval 同格式。
- 判定规则：
  - 重叠判定含端点相接（[1,2] 与 [2,3] 相接，合并成 [1,3]）。
  - new_interval 完全落在某个区间内部时，结果不变（该区间原样保留）。
  - new_interval 在所有区间之前或之后时，直接放到对应位置。
  - 返回结果按 start 升序，相邻区间互不相接。
  - 每个区间用长度 2 的 list 表示。
- 边界怎么算：
  - intervals 为空 -> 只有 new_interval 一个元素的结果。
  - 合并可能一次吞掉连续多个区间。
- 返回：list（元素为长度 2 的 list）。
