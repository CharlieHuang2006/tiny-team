# run_length_encode(s)：字符串，长度 0..200，字符来自字母（含大小写）
from _lib import seed, rstr, LETTERS, LOWER


def gen():
    r = seed()
    cases = [('',), ('a',), ('aa',), ('a' * 10,), ('a' * 200,), ('aaabb',),
             ('abc',), ('AaA',), ('aA',), ('ab' * 100,), ('aabbaa',)]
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
