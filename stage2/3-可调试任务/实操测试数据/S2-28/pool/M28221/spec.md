# 1410 merge_intervals

- 函数：merge_intervals(intervals)
- 做什么：合并所有重叠或相接的区间，返回合并后的区间列表。
- 输入范围：intervals 是列表，每个元素是长度 2 的列表 [start, end]，start、end 为整数且 start <= end；输入可能未排序。
- 判定规则：
  - 两个区间只要满足 end1 >= start2 或 end2 >= start1（含端点相接，例如 [1,4] 和 [4,5]）就算重叠，合并成 [min(start1,start2), max(end1,end2)]。
  - 完全被包含的区间被外层吞掉（例如 [2,3] 落在 [1,10] 里）。
  - 返回结果按 start 升序排列，且结果中任意两个相邻区间都满足 end1 < start2（不能再合并）。
  - 每个区间用长度 2 的 list（不是 tuple）表示。
- 边界怎么算：
  - 空列表 -> 空列表 []。
  - 只有一个区间 -> 原样返回（变成 list 的 list）。
  - 互不相接的两个区间 -> 两个都保留，按 start 排序。
- 返回：list（元素为长度 2 的 list）。
