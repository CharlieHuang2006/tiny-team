# count_vowels(s)：字符串，长度 0..200，大小写字母+其他字符
from _lib import seed, rstr, LETTERS, LOWER, DIGITS, PUNCT, UPPER


def gen():
    r = seed()
    cases = [('',), ('a',), ('A',), ('aeiou',), ('AEIOU',), ('xyz',), ('aA',),
             ('hello world',), ('a' * 200,), ('bcdfg',), ('y',), ('AaEeIiOoUu',)]
    for _ in range(2000):
        n = r.randint(0, 200)
        x = r.random()
        if x < 0.4:
            s = rstr(r, 'aeiouAEIOUxyz', n)
        elif x < 0.7:
            s = rstr(r, LETTERS, n)
        else:
            s = rstr(r, LETTERS + DIGITS + PUNCT, n)
        cases.append((s,))
    return cases
