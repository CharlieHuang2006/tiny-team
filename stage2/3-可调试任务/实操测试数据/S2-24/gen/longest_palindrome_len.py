# longest_palindrome_len(s)：s 只含小写字母，长度 0..200
from _lib import seed, rstr, LOWER


def gen():
    r = seed()
    cases = [('',), ('a',), ('ab',), ('aa',), ('aba',), ('abba',), ('abcd',),
             ('a' * 200,), ('ab' * 100,), ('abcba',), ('zz',), ('abacdfgdcaba',)]
    for _ in range(2000):
        n = r.randint(0, 200)
        x = r.random()
        if x < 0.4:
            s = rstr(r, 'ab', n)
        elif x < 0.7:
            s = rstr(r, 'abc', n)
        else:
            s = rstr(r, LOWER, n)
        cases.append((s,))
    return cases
