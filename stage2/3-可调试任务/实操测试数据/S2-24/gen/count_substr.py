# count_substr(s,sub)：s、sub 都只含小写字母；s 长度 0..200，sub 长度 0..10
from _lib import seed, rstr, LOWER


def gen():
    r = seed()
    cases = [('', 'a'), ('a', ''), ('', ''), ('aaaa', 'aa'), ('aaa', 'aa'),
             ('abc', 'abc'), ('abc', 'abcd'), ('aaaaa', 'a'), ('ababab', 'ab'),
             ('aaa', 'a'), ('ab', 'b'), ('a' * 200, 'aa'), ('a' * 200, 'a')]
    for _ in range(2000):
        n = r.randint(0, 200)
        if r.random() < 0.4:
            s = rstr(r, 'ab', n)
        else:
            s = rstr(r, 'abc', n) if r.random() < 0.5 else rstr(r, LOWER, n)
        m = r.randint(0, 10)
        sub = rstr(r, 'abc', m) if r.random() < 0.7 else rstr(r, LOWER, m)
        cases.append((s, sub))
    return cases
