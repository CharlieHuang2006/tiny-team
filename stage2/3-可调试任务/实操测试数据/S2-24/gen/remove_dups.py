# remove_dups(s)：小写字母，长度 0..200
from _lib import seed, rstr, LOWER


def gen():
    r = seed()
    cases = [('',), ('a',), ('aa',), ('aabbaa',), ('abc',), ('a' * 200,),
             ('abba',), ('aabbcc',), ('zzzz',), ('aba',)]
    for _ in range(2000):
        n = r.randint(0, 200)
        if r.random() < 0.4:
            s = rstr(r, 'ab', n)
        elif r.random() < 0.5:
            s = rstr(r, 'abc', n)
        else:
            s = rstr(r, LOWER, n)
        cases.append((s,))
    return cases
