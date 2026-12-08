import random

LOWER = 'abcdefghijklmnopqrstuvwxyz'
UPPER = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
LETTERS = LOWER + UPPER
DIGITS = '0123456789'
PUNCT = ' .,!?-_/:;'


def seed():
    # 固定种子：每个 gen 文件各自建一个 Random(2024)
    return random.Random(2024)


def rstr(r, alpha, n):
    out = []
    for _ in range(n):
        out.append(alpha[r.randrange(len(alpha))])
    return ''.join(out)


def rints(r, n, lo, hi):
    out = []
    for _ in range(n):
        out.append(r.randint(lo, hi))
    return out


def rmatrix(r, rows, cols, lo, hi):
    m = []
    for _ in range(rows):
        m.append(rints(r, cols, lo, hi))
    return m


def rnested(r, depth, maxitems, lo, hi):
    # depth = 当前这一层的层号（顶层 = 1），最多 4 层
    n = r.randint(0, maxitems)
    out = []
    for _ in range(n):
        if depth < 4 and r.random() < 0.35:
            out.append(rnested(r, depth + 1, maxitems, lo, hi))
        else:
            out.append(r.randint(lo, hi))
    return out


def rwords(r, maxn, maxlen, alpha=LOWER):
    n = r.randint(0, maxn)
    out = []
    for _ in range(n):
        out.append(rstr(r, alpha, r.randint(1, maxlen)))
    return out


def rsorted_pairs(r, n, lo, hi):
    # 严格升序、互不相接：[s,e] 之后的下一个 start > e
    out = []
    cur = lo
    for _ in range(n):
        if cur > hi:
            break
        s = r.randint(cur, hi)
        e = r.randint(s, hi)
        out.append([s, e])
        cur = e + r.randint(1, 5)
    return out


def rpairs_unsorted(r, n, lo, hi):
    out = []
    for _ in range(n):
        s = r.randint(lo, hi)
        e = r.randint(s, hi)
        out.append([s, e])
    return out


def rvalidparens(r, pairs):
    # 合法括号串，pairs 对
    if pairs <= 0:
        return ''
    k = r.randint(0, pairs - 1)
    return '(' + rvalidparens(r, k) + ')' + rvalidparens(r, pairs - 1 - k)


def int_to_roman(n):
    # 供生成器构造合法罗马数字输入
    syms = ['M', 'CM', 'D', 'CD', 'C', 'XC', 'L', 'XL', 'X', 'IX', 'V', 'IV', 'I']
    vals = [1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1]
    out = []
    i = 0
    while i < 13:
        while n >= vals[i]:
            n -= vals[i]
            out.append(syms[i])
        i += 1
    return ''.join(out)
