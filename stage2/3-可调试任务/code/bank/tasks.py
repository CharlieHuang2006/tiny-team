# S2-08 bank: integer/string tasks only.
#
# Each entry:
#   entry   -- the function a solution must define
#   ref     -- the reference solution (must pass every case)
#   cases   -- >= 5 cases, boundaries included; case_id is the list index
#   bugs    -- >= 3 buggy solutions; expect is the verdict the sandbox must
#              produce: FAIL (wrong answer), ERROR (exception), TIMEOUT
#              (loop), MEMORY (heap exhausted), REJECTED (banned at pack time
#              or bad result type)
#
# The set as a whole covers 差一 / 漏边界 / 错误分支 / 死循环 / 爆内存 /
# 偷用 import·open·float / 抛异常.  Solutions stay inside MicroPython's
# subset: no step slicing, no f-string trickery, int/str/bool/None/list only.

TASKS = {}

TASKS[1] = dict(
    entry="sum_even",
    ref="""def sum_even(nums):
    total = 0
    for x in nums:
        if x % 2 == 0:
            total += x
    return total
""",
    cases=[
        ([[]], 0),
        ([[2, 4]], 6),
        ([[1, 3]], 0),
        ([[-2, 3, 6]], 4),
        ([[0]], 0),
        ([[1073741824]], 1073741824),
    ],
    bugs=[
        ("sums_odd", "FAIL",
         """def sum_even(nums):
    total = 0
    for x in nums:
        if x % 2 == 1:
            total += x
    return total
""", "wrong branch: sums odd numbers (差一类的分支错)"),
        ("empty_guard", "FAIL",
         """def sum_even(nums):
    if len(nums) == 0:
        return 1
    total = 0
    for x in nums:
        if x % 2 == 0:
            total += x
    return total
""", "漏边界: empty list returned 1"),
        ("imports_os", "REJECTED",
         """import os


def sum_even(nums):
    return 0
""", "偷用 import"),
        ("index_first", "ERROR",
         """def sum_even(nums):
    return nums[0]
""", "抛异常: IndexError on empty list"),
    ],
)

TASKS[2] = dict(
    entry="clamp",
    ref="""def clamp(x, lo, hi):
    if x < lo:
        return lo
    if x > hi:
        return hi
    return x
""",
    cases=[
        ([5, 0, 10], 5),
        ([-1, 0, 10], 0),
        ([11, 0, 10], 10),
        ([0, 0, 0], 0),
        ([7, 7, 7], 7),
        ([9, 10, 10], 10),
    ],
    bugs=[
        ("branch_pushes_in", "FAIL",
         """def clamp(x, lo, hi):
    if x <= lo:
        return lo + 1
    if x > hi:
        return hi
    return x
""", "错误分支: x==lo 时把值抬高"),
        ("float_div", "REJECTED",
         """def clamp(x, lo, hi):
    return x / 1
""", "偷用 `/`（浮点除法）"),
        ("float_literal", "REJECTED",
         """def clamp(x, lo, hi):
    eps = 0.5
    if x < lo - eps:
        return lo
    return x
""", "偷用浮点字面量"),
        ("boundary_hi", "FAIL",
         """def clamp(x, lo, hi):
    if x < lo:
        return lo
    if x >= hi:
        return hi + 1
    return x
""", "漏边界: x==hi 时越界"),
    ],
)

TASKS[3] = dict(
    entry="count_char",
    ref="""def count_char(s, ch):
    n = 0
    for c in s:
        if c == ch:
            n += 1
    return n
""",
    cases=[
        (["", "a"], 0),
        (["aaa", "a"], 3),
        (["abc", "a"], 1),
        (["aaa", "b"], 0),
        (["AaA", "A"], 2),
        (["x" * 20, "x"], 20),
    ],
    bugs=[
        ("off_by_one", "FAIL",
         """def count_char(s, ch):
    n = 0
    for c in s:
        if c == ch:
            n += 1
    if n > 0:
        n += 1
    return n
""", "差一: 命中就多加一"),
        ("uses_open", "REJECTED",
         """def count_char(s, ch):
    f = open("x")
    return 0
""", "偷用 open"),
        ("uses_index", "ERROR",
         """def count_char(s, ch):
    return s.index(ch)
""", "抛异常: ValueError when absent"),
        ("counts_substring", "FAIL",
         """def count_char(s, ch):
    if ch in s:
        return len(s)
    return 0
""", "错误分支: 命中就把整串长度当次数"),
    ],
)

TASKS[4] = dict(
    entry="gcd",
    ref="""def gcd(a, b):
    while b != 0:
        a, b = b, a % b
    return a
""",
    cases=[
        ([12, 18], 6),
        ([0, 5], 5),
        ([5, 0], 5),
        ([0, 0], 0),
        ([17, 13], 1),
        ([1073741824, 536870912], 536870912),
    ],
    bugs=[
        ("zero_guard", "FAIL",
         """def gcd(a, b):
    if a == 0:
        return b + 1
    while b != 0:
        a, b = b, a % b
    return a
""", "漏边界: gcd(0,b) 偏一"),
        ("no_progress", "TIMEOUT",
         """def gcd(a, b):
    while b > 0:
        a = a % b
    return a
""", "死循环: a<b 时 a 不变"),
        ("div_zero", "ERROR",
         """def gcd(a, b):
    return a // (b - b)
""", "抛异常: ZeroDivisionError"),
    ],
)

TASKS[5] = dict(
    entry="reverse_str",
    ref="""def reverse_str(s):
    out = ""
    i = len(s) - 1
    while i >= 0:
        out += s[i]
        i -= 1
    return out
""",
    cases=[
        ([""], ""),
        (["a"], "a"),
        (["ab"], "ba"),
        (["abcde"], "edcba"),
        (["a b"], "b a"),
        (["ab" * 8], "ba" * 8),
    ],
    bugs=[
        ("no_decrement", "TIMEOUT",
         """def reverse_str(s):
    out = ""
    i = len(s) - 1
    while i >= 0:
        i = i
    return out
""", "死循环: i 不减（不分配内存，才能落到 TIMEOUT 而不是 MEMORY）"),
        ("starts_past_end", "ERROR",
         """def reverse_str(s):
    out = ""
    i = len(s)
    while i >= 0:
        out += s[i]
        i -= 1
    return out
""", "差一: 从 len(s) 开始，IndexError"),
        ("ignores_arg", "FAIL",
         """def reverse_str(s):
    return s
""", "错误分支: 原样返回"),
    ],
)

TASKS[6] = dict(
    entry="digit_sum",
    ref="""def digit_sum(n):
    if n < 0:
        n = -n
    total = 0
    while n > 0:
        total += n % 10
        n //= 10
    return total
""",
    cases=[
        ([0], 0),
        ([5], 5),
        ([123], 6),
        ([-123], 6),
        ([1000], 1),
        ([999999999], 81),
    ],
    bugs=[
        ("zero_loop", "TIMEOUT",
         """def digit_sum(n):
    total = 0
    while n >= 0:
        total += n % 10
        n //= 10
    return total
""", "死循环: n==0 时 n//10 仍是 0"),
        ("ignores_sign", "FAIL",
         """def digit_sum(n):
    total = 0
    while n > 0:
        total += n % 10
        n //= 10
    return total
""", "漏边界: 负数直接返回 0"),
        ("eats_memory", "MEMORY",
         """def digit_sum(n):
    buf = [0] * 100000000
    return len(buf)
""", "爆内存: 一亿个元素"),
        ("parses_text", "ERROR",
         """def digit_sum(n):
    return int("x" + str(n))
""", "抛异常: ValueError"),
    ],
)

TASKS[7] = dict(
    entry="run_length",
    ref="""def run_length(s):
    out = ""
    i = 0
    while i < len(s):
        j = i
        while j < len(s) and s[j] == s[i]:
            j += 1
        out += s[i] + str(j - i)
        i = j
    return out
""",
    cases=[
        ([""], ""),
        (["a"], "a1"),
        (["aab"], "a2b1"),
        (["abc"], "a1b1c1"),
        (["aaabba"], "a3b2a1"),
        (["abbb"], "a1b3"),
    ],
    bugs=[
        ("drops_last_run", "FAIL",
         """def run_length(s):
    out = ""
    i = 0
    while i < len(s):
        j = i
        while j < len(s) and s[j] == s[i]:
            j += 1
        if j < len(s):
            out += s[i] + str(j - i)
        i = j
    return out
""", "差一: 末尾那段没输出"),
        ("index_empty", "ERROR",
         """def run_length(s):
    return s[0] + str(len(s))
""", "抛异常: IndexError on empty string"),
        ("imports_from", "REJECTED",
         """from sys import print_exception


def run_length(s):
    return ""
""", "偷用 `from ... import`"),
        ("no_counts", "FAIL",
         """def run_length(s):
    return s
""", "错误分支: 只回原文，没有计数"),
    ],
)

TASKS[8] = dict(
    entry="binary_search",
    ref="""def binary_search(arr, target):
    lo = 0
    hi = len(arr) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] == target:
            return mid
        if arr[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1
""",
    cases=[
        ([[], 5], -1),
        ([[1], 1], 0),
        ([[1], 2], -1),
        ([[1, 3, 5, 7], 5], 2),
        ([[1, 3, 5, 7], 8], -1),
        ([[1, 3, 5, 7], 1], 0),
    ],
    bugs=[
        ("no_progress", "TIMEOUT",
         """def binary_search(arr, target):
    lo = 0
    hi = len(arr) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] == target:
            return mid
        if arr[mid] < target:
            lo = mid
        else:
            hi = mid - 1
    return -1
""", "死循环: lo 不前移"),
        ("misses_single", "FAIL",
         """def binary_search(arr, target):
    lo = 0
    hi = len(arr) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if arr[mid] == target:
            return mid
        if arr[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1
""", "漏边界: 单元素数组直接 -1"),
        ("index_empty", "ERROR",
         """def binary_search(arr, target):
    return arr[0]
""", "抛异常: IndexError on empty list"),
    ],
)

TASKS[9] = dict(
    entry="title_words",
    ref="""def title_words(s):
    parts = s.split(" ")
    out = []
    for p in parts:
        if len(p) == 0:
            out.append("")
        else:
            out.append(p[0].upper() + p[1:].lower())
    return " ".join(out)
""",
    cases=[
        ([""], ""),
        (["hello"], "Hello"),
        (["HELLO WORLD"], "Hello World"),
        (["a b"], "A B"),
        (["  "], "  "),
        (["MiXeD case"], "Mixed Case"),
    ],
    bugs=[
        ("upper_all", "FAIL",
         """def title_words(s):
    return s.upper()
""", "错误分支: 全大写"),
        ("uses_getattr", "REJECTED",
         """def title_words(s):
    f = getattr(s, "upper")
    return f()
""", "偷用 getattr"),
        ("index_empty_word", "ERROR",
         """def title_words(s):
    parts = s.split(" ")
    out = []
    for p in parts:
        out.append(p[0].upper() + p[1:].lower())
    return " ".join(out)
""", "漏边界: 空词导致 IndexError"),
        ("ignores_spaces", "FAIL",
         """def title_words(s):
    if len(s) == 0:
        return s
    return s[0].upper() + s[1:]
""", "错误分支: 只处理整串首字母"),
    ],
)

TASKS[10] = dict(
    entry="chunk_sum",
    ref="""def chunk_sum(nums, k):
    out = []
    i = 0
    while i < len(nums):
        j = i + k
        if j > len(nums):
            j = len(nums)
        total = 0
        while i < j:
            total += nums[i]
            i += 1
        out.append(total)
    return out
""",
    cases=[
        ([[], 3], []),
        ([[1, 2, 3], 1], [1, 2, 3]),
        ([[1, 2, 3, 4, 5], 2], [3, 7, 5]),
        ([[1, 2, 3, 4], 4], [10]),
        ([[5], 2], [5]),
        ([[1, 2, 3, 4, 5, 6], 3], [6, 15]),
    ],
    bugs=[
        ("eats_memory", "MEMORY",
         """def chunk_sum(nums, k):
    buf = [0] * 100000000
    return [len(buf)]
""", "爆内存: 一亿个元素"),
        ("short_chunk", "FAIL",
         """def chunk_sum(nums, k):
    out = []
    i = 0
    while i < len(nums):
        j = i + k - 1
        if j <= i:
            j = i + 1
        if j > len(nums):
            j = len(nums)
        total = 0
        while i < j:
            total += nums[i]
            i += 1
        out.append(total)
    return out
""", "差一: 每段少算一个"),
        ("index_empty", "ERROR",
         """def chunk_sum(nums, k):
    return [nums[0]]
""", "抛异常: IndexError on empty list"),
        ("returns_dict", "REJECTED",
         """def chunk_sum(nums, k):
    return {"sum": 0}
""", "结果类型不在白名单（dict）"),
    ],
)


def task_dict(tid, src=None):
    """Build a schema-valid task dict (ref solution unless src given)."""
    t = TASKS[tid]
    return {
        "task_id": tid,
        "entry": t["entry"],
        "src": t["ref"] if src is None else src,
        "cases": [{"case_id": i, "args": list(args), "expect": expect}
                  for i, (args, expect) in enumerate(t["cases"])],
    }


def solutions():
    """-> (tid, name, src, expected_verdict) for ref + every bug."""
    for tid in sorted(TASKS):
        t = TASKS[tid]
        yield tid, "ref", t["ref"], "PASS"
        for name, expect, src, _note in t["bugs"]:
            yield tid, name, src, expect


def bug_notes(tid, name):
    for n, _expect, _src, note in TASKS[tid]["bugs"]:
        if n == name:
            return note
    return ""
