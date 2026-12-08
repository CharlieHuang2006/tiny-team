# S2-19 doubts（Logos，v1 冻结前记录）

本轮 **0 条**：26 题的 `spec/<id>.md` 与 `in/<id>.json` 逐条对过（spec 的边界约定、返回类型、排序/空格规则对每一条用例的 args 与 expect 都成立），没有发现「用例与题意矛盾」。

- 1524 justify_lines 曾被我误记为矛盾：第一次用 `tr -d ' '` 压缩用例做交叉核对，把**字符串里的空格也删掉了**，看到 `expect` 像是「词直接拼接」。按原文件重读（`in/1524.json` 第 69/70/85 行）实际是 `"this    is    an"`、`"example  of text"`、`"a    bb"`，正是 spec 要求的「非最后一行填满到 width、余数给靠左间隙」；`"ab cd"`(width 5)、`"a b"`/`"c d"`(width 3)、`"hello world"`(width 11) 也都对得上。误记已撤销，实现按 spec 写、与用例一致。
