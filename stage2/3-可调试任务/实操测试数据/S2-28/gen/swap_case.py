# swap_case(s)：字符串，长度 0..200；只认 ASCII 字母
from _lib import seed, rstr, LETTERS, DIGITS, PUNCT


def gen():
    r = seed()
    cases = [('',), ('a',), ('A',), ('aA',), ('Aa',), ('Hello World',),
             ('123',), ('a1B2',), ('a' * 200,), ('A' * 200,), ('!@#',),
             ('zZ',), ('Hello, World! 123',)]
    for _ in range(2000):
        n = r.randint(0, 200)
        x = r.random()
        if x < 0.4:
            s = rstr(r, LETTERS, n)
        elif x < 0.7:
            s = rstr(r, LETTERS + DIGITS, n)
        else:
            s = rstr(r, LETTERS + DIGITS + PUNCT, n)
        cases.append((s,))
    return cases
