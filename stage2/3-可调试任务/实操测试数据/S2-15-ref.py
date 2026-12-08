#!/usr/bin/env python3
"""S2-15 第三步（补）：15xx 只有一份实现，没有 13xx 那样的对照。

做法：按 spec 的输入范围随机造输入，和**另写的参考实现**比（参考实现只用 spec 里的
话直译，能直接借 Python 自带的就借：zip、groupby、os.path.commonprefix、eval）。
对不上 => 用例没覆盖到的 bug 候选。

用法：python3 S2-15-ref.py [--json]
"""
import itertools
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TRIALS = 400


def load(tid):
    with open(os.path.join(HERE, "S2-19", "v2", "%d.json" % tid), encoding="utf-8") as f:
        return json.load(f)


def norm(v):
    if isinstance(v, (list, tuple)):
        return [norm(x) for x in v]
    return v


def call(src, entry, args):
    ns = {}
    exec(compile(src, "<src>", "exec"), ns)
    return norm(ns[entry](*[list(a) if isinstance(a, list) else a for a in args]))


# ---------- 参考实现（按 spec 直译） ----------
def ref_edit_distance(a, b):
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i]
        for j in range(1, len(b) + 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (0 if a[i - 1] == b[j - 1] else 1)))
        prev = cur
    return prev[len(b)]


def ref_lcs(a, b):
    return len(_lcs(a, b))


def _lcs(a, b):
    if not a or not b:
        return ""
    if a[0] == b[0]:
        return a[0] + _lcs(a[1:], b[1:])
    return max(_lcs(a[1:], b), _lcs(a, b[1:]), key=len)


def ref_coin_change(coins, amount):
    ways = [0] * (amount + 1)
    ways[0] = 1
    for c in coins:
        for t in range(c, amount + 1):
            ways[t] += ways[t - c]
    return ways[amount]


def ref_lis(nums):
    """枚举全部子序列，挑最长的严格递增。"""
    best = 0
    n = len(nums)
    for mask in range(1 << n):
        seq = [nums[i] for i in range(n) if mask >> i & 1]
        if all(seq[i] < seq[i + 1] for i in range(len(seq) - 1)):
            if len(seq) > best:
                best = len(seq)
    return best


def ref_max_subarray(nums):
    if not nums:
        return 0
    best = None
    for i in range(len(nums)):
        s = 0
        for j in range(i, len(nums)):
            s += nums[j]
            if best is None or s > best:
                best = s
    return best


def ref_eval(expr):
    return eval(expr, {"__builtins__": {}}, {})  # 输入只含数字 +-*// 和括号，没有名字


ROMAN = [('M', 1000), ('CM', 900), ('D', 500), ('CD', 400), ('C', 100),
         ('XC', 90), ('L', 50), ('XL', 40), ('X', 10), ('IX', 9),
         ('V', 5), ('IV', 4), ('I', 1)]


def ref_int_to_roman(n):
    out = ""
    for sym, val in ROMAN:
        while n >= val:
            out += sym
            n -= val
    return out


def ref_roman_to_int(s):
    v = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    total = 0
    for i, ch in enumerate(s):
        if i + 1 < len(s) and v[s[i + 1]] > v[ch]:
            total -= v[ch]
        else:
            total += v[ch]
    return total


def ref_int_to_base(n, base):
    return "-" + _digits(-n, base) if n < 0 else _digits(n, base)


def _digits(n, base):
    if n == 0:
        return "0"
    out = ""
    while n > 0:
        out = "0123456789abcdefghijklmnopqrstuvwxyz"[n % base] + out
        n //= base
    return out


def ref_merge(intervals):
    best = None
    got = []
    for s, e in sorted(intervals):
        if got and s <= got[-1][1]:
            if e > got[-1][1]:
                got[-1][1] = e
        else:
            got.append([s, e])
    return got


def ref_insert(intervals, new):
    return ref_merge([[a, b] for a, b in intervals] + [[new[0], new[1]]])


def ref_intersect(a, b):
    out = []
    for s1, e1 in a:
        for s2, e2 in b:
            lo = max(s1, s2)
            hi = min(e1, e2)
            if lo <= hi:
                out.append([lo, hi])
    return sorted(out)


def ref_total_covered(intervals):
    return sum(e - s for s, e in ref_merge(intervals))


def ref_simplify(path):
    stack = []
    for p in path.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            if stack:
                stack.pop()
        else:
            stack.append(p)
    return "/" + "/".join(stack)


def ref_min_add(s):
    need_open = 0
    depth = 0
    for c in s:
        if c == "(":
            depth += 1
        else:
            if depth == 0:
                need_open += 1
            else:
                depth -= 1
    return need_open + depth


def ref_remove_outer(s):
    out = ""
    depth = 0
    for c in s:
        if c == "(":
            if depth:
                out += c
            depth += 1
        else:
            depth -= 1
            if depth:
                out += c
    return out


def ref_spiral(m):
    if not m:
        return []
    out = []
    top, bottom, left, right = 0, len(m) - 1, 0, len(m[0]) - 1
    while top <= bottom and left <= right:
        for c in range(left, right + 1):
            out.append(m[top][c])
        for r in range(top + 1, bottom + 1):
            out.append(m[r][right])
        if top < bottom:
            for c in range(right - 1, left - 1, -1):
                out.append(m[bottom][c])
        if left < right:
            for r in range(bottom - 1, top, -1):
                out.append(m[r][left])
        top, bottom, left, right = top + 1, bottom - 1, left + 1, right - 1
    return out


def ref_rotate90(m):
    if not m:
        return []
    return [list(row) for row in zip(*m[::-1])]


def ref_islands(grid):
    if not grid:
        return 0
    rows, cols = len(grid), len(grid[0])
    seen = set()
    count = 0

    def flood(r, c):
        todo = [(r, c)]
        while todo:
            y, x = todo.pop()
            if (y, x) in seen:
                continue
            seen.add((y, x))
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ny, nx = y + dy, x + dx
                if 0 <= ny < rows and 0 <= nx < cols and grid[ny][nx] == 1 and (ny, nx) not in seen:
                    todo.append((ny, nx))

    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == 1 and (r, c) not in seen:
                count += 1
                flood(r, c)
    return count


def ref_transpose(m):
    if not m:
        return []
    return [list(row) for row in zip(*m)]


def ref_longest_pal(s):
    best = 0
    for i in range(len(s)):
        for j in range(i + 1, len(s) + 1):
            t = s[i:j]
            if t == t[::-1]:
                best = max(best, len(t))
    return best


def ref_compress(s):
    out = []
    for ch, g in itertools.groupby(s):
        n = len(list(g))
        out.append(ch if n == 1 else ch + str(n))
    return "".join(out)


def ref_collapse(s):
    prev = None
    while prev != s:
        prev = s
        out = []
        i = 0
        while i < len(s):
            if i + 1 < len(s) and s[i] == s[i + 1]:
                i += 2
            else:
                out.append(s[i])
                i += 1
        s = "".join(out)
    return s


def ref_lcp(words):
    if not words:
        return ""
    best = words[0]
    for w in words[1:]:
        k = 0
        while k < len(best) and k < len(w) and best[k] == w[k]:
            k += 1
        best = best[:k]
    return best


def ref_justify(words, width):
    """按 spec 从头写一遍：贪心分行 + 非末行两端对齐（左侧间隙多拿余数）。"""
    lines = []
    i = 0
    while i < len(words):
        j = i + 1
        wsum = len(words[i])
        while j < len(words) and wsum + (j - i - 1) + 1 + len(words[j]) <= width:
            wsum += len(words[j])
            j += 1
        line_words = words[i:j]
        if j >= len(words) or len(line_words) == 1:
            lines.append(" ".join(line_words))
        else:
            gaps = len(line_words) - 1
            total_sp = width - wsum
            base, extra = divmod(total_sp, gaps)
            line = line_words[0]
            for g in range(gaps):
                line += " " * (base + (1 if g < extra else 0)) + line_words[g + 1]
            lines.append(line)
        i = j
    return lines


def ref_longest_valid_parens(s):
    best = 0
    for i in range(len(s)):
        depth = 0
        for j in range(i, len(s)):
            depth += 1 if s[j] == "(" else -1
            if depth < 0:
                break
            if depth == 0 and j - i + 1 > best:
                best = j - i + 1
    return best


# ---------- 造输入（按 spec 的输入范围） ----------
def rand_str(rng, alphabet, lo, hi):
    return "".join(rng.choice(alphabet) for _ in range(rng.randint(lo, hi)))


def rand_matrix(rng, rows_lo, rows_hi, cols_lo, cols_hi, val):
    rows = rng.randint(rows_lo, rows_hi)
    cols = rng.randint(cols_lo, cols_hi)
    return [[val(rng) for _ in range(cols)] for _ in range(rows)]


def rand_intervals(rng, n_lo, n_hi, sorted_pairs=False):
    n = rng.randint(n_lo, n_hi)
    out = []
    cur = rng.randint(-5, 5)
    for _ in range(n):
        s = cur if sorted_pairs else rng.randint(-5, 20)
        e = s + rng.randint(0, 5)
        out.append([s, e])
        cur = e + rng.randint(2, 4) if sorted_pairs else 0
    return out


def rand_balanced(rng, pairs):
    """造合法括号串：随机递归展开。"""
    if pairs == 0:
        return ""
    k = rng.randint(0, pairs - 1)
    return "(" + rand_balanced(rng, k) + ")" + rand_balanced(rng, pairs - 1 - k)


GENS = {
    1501: lambda r: [rand_str(r, "abc", 0, 6), rand_str(r, "abc", 0, 6)],
    1502: lambda r: [rand_str(r, "abc", 0, 6), rand_str(r, "abc", 0, 6)],
    1503: lambda r: [sorted(set(r.randint(1, 9) for _ in range(r.randint(0, 4)))), r.randint(0, 20)],
    1504: lambda r: [[r.randint(-4, 4) for _ in range(r.randint(0, 6))]],
    1505: lambda r: [[r.randint(-5, 5) for _ in range(r.randint(0, 6))]],
    1506: lambda r: [_rand_expr(r)],
    1507: lambda r: [ref_int_to_roman(r.randint(1, 3999))],
    1508: lambda r: [r.randint(1, 3999)],
    1509: lambda r: [r.randint(-1000, 1000), r.randint(2, 36)],
    1510: lambda r: [rand_intervals(r, 0, 5)],
    1511: lambda r: [rand_intervals(r, 0, 4, sorted_pairs=True), _rand_single(r)],
    1512: lambda r: [rand_intervals(r, 0, 3, sorted_pairs=True),
                    rand_intervals(r, 0, 3, sorted_pairs=True)],
    1513: lambda r: [rand_intervals(r, 0, 5)],
    1514: lambda r: [rand_str(r, "()", 0, 8)],
    1515: lambda r: [_rand_path(r)],
    1516: lambda r: [rand_str(r, "()", 0, 8)],
    1517: lambda r: [_rand_ok(r)],
    1518: lambda r: [rand_matrix(r, 0, 4, 0, 4, lambda x: x.randint(-9, 9))],
    1519: lambda r: [rand_matrix(r, 0, 4, 0, 4, lambda x: x.randint(-9, 9))],
    1520: lambda r: [rand_matrix(r, 0, 4, 0, 4, lambda x: x.randint(0, 1))],
    1521: lambda r: [rand_matrix(r, 0, 4, 0, 4, lambda x: x.randint(-9, 9))],
    1522: lambda r: [rand_str(r, "abc", 0, 7)],
    1523: lambda r: [rand_str(r, "abAB", 0, 8)],
    1524: lambda r: [[rand_str(r, "abc", 1, 4) for _ in range(r.randint(0, 6))], r.randint(5, 12)],
    1525: lambda r: [rand_str(r, "abc", 0, 8)],
    1526: lambda r: [[rand_str(r, "abc", 0, 4) for _ in range(r.randint(0, 4))]],
}


def _rand_expr(rng):
    """造算式：输入范围要求不含一元负号、不含空格、// 右操作数 > 0。"""
    def atom(depth):
        if depth <= 0 or rng.random() < 0.35:
            return str(rng.randint(0, 20))
        if rng.random() < 0.3:
            return "(" + atom(depth - 1) + ")"
        op = rng.choice(["+", "-", "*", "//"])
        if op == "//":
            return atom(depth - 1) + "//" + str(rng.randint(1, 9))
        return atom(depth - 1) + op + atom(depth - 1)
    return atom(rng.randint(1, 3))


def _rand_single(rng):
    s = rng.randint(-2, 20)
    return [s, s + rng.randint(0, 5)]


def _rand_path(rng):
    segs = [rng.choice(["a", "b", "cc", ".", "..", "...", "", "d1"]) for _ in range(rng.randint(0, 5))]
    return "/" + "/".join(segs)


def _rand_ok(rng):
    return rand_balanced(rng, rng.randint(0, 3))


REFS = {
    1501: ref_edit_distance, 1502: ref_lcs, 1503: ref_coin_change, 1504: ref_lis,
    1505: ref_max_subarray, 1506: ref_eval, 1507: ref_roman_to_int, 1508: ref_int_to_roman,
    1509: ref_int_to_base, 1510: ref_merge, 1511: ref_insert, 1512: ref_intersect,
    1513: ref_total_covered, 1514: ref_longest_valid_parens, 1515: ref_simplify,
    1516: ref_min_add, 1517: ref_remove_outer, 1518: ref_spiral, 1519: ref_rotate90,
    1520: ref_islands, 1521: ref_transpose, 1522: ref_longest_pal, 1523: ref_compress,
    1524: ref_justify, 1525: ref_collapse, 1526: ref_lcp,
}


def main():
    rng = random.Random(20261129)
    bad = []
    checked = 0
    for tid in sorted(GENS):
        t = load(tid)
        for _ in range(TRIALS):
            args = GENS[tid](rng)
            try:
                got = call(t["src"], t["entry"], args)
            except Exception as e:
                bad.append({"task": tid, "args": args, "kind": "src_raises",
                            "detail": type(e).__name__})
                continue
            try:
                want = norm(REFS[tid](*args))
            except Exception as e:
                bad.append({"task": tid, "args": args, "kind": "ref_raises",
                            "detail": type(e).__name__})
                continue
            checked += 1
            if json.dumps(got, sort_keys=True) != json.dumps(want, sort_keys=True):
                bad.append({"task": tid, "args": args, "kind": "mismatch",
                            "src": got, "ref": want})
    print("checked:", checked, "problems:", len(bad))
    for b in bad[:40]:
        print(" ", b)
    if "--json" in sys.argv:
        with open(os.path.join(HERE, "S2-15-ref.json"), "w", encoding="utf-8") as f:
            json.dump(bad, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
