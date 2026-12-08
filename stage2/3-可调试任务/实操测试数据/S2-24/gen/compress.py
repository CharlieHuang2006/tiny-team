# compress(s)：长度 0..200，大小写英文字母
from _lib import seed, rstr, LETTERS, LOWER, UPPER


def gen():
    r = seed()
    cases = [('',), ('a',), ('aa',), ('a' * 10,), ('a' * 12,), ('abcd',),
             ('aaAAaa',), ('a' * 9,), ('a' * 11,), ('a' * 200,), ('AaA',),
             ('aabbaa',), ('z' * 100 + 'Z' * 100,)]
    for _ in range(2000):
        n = r.randint(0, 200)
        if r.random() < 0.4:
            s = rstr(r, 'ab', n)
        elif r.random() < 0.5:
            s = rstr(r, LETTERS, n)
        else:
            s = rstr(r, LOWER, n)
        cases.append((s,))
    return cases
