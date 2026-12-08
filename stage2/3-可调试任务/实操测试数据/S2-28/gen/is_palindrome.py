# is_palindrome(s)：字符串（忽略空格与大小写），取字母+空格，长度 0..200
from _lib import seed, rstr, LETTERS, LOWER


def gen():
    r = seed()
    cases = [('',), ('a',), ('ab',), ('aba',), ('A b a',), ('abc',), (' ',),
             ('a a',), ('AbBa',), ('aa',), ('a b c',), ('A man a plan a canal Panama',),
             (' ' * 10,), ('ab' * 100,)]
    for _ in range(2000):
        n = r.randint(0, 200)
        if r.random() < 0.35:
            # 构造回文（可能带空格）
            half = rstr(r, 'abAB ', (n + 1) // 2)
            s = (half + half[::-1])[:n]
        else:
            s = rstr(r, 'ab AB' if r.random() < 0.5 else LETTERS, n)
        cases.append((s,))
    return cases
