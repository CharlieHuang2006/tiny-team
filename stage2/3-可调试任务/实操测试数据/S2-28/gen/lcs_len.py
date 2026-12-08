# lcs_len(a,b)：a、b 只含小写字母，长度各 0..60
from _lib import seed, rstr, LOWER


def gen():
    r = seed()
    cases = [('', ''), ('', 'a'), ('a', ''), ('a', 'a'), ('abc', 'abc'),
             ('abc', 'ac'), ('abc', 'def'), ('a' * 60, 'a' * 60),
             ('a' * 60, 'b' * 60), ('abcde', 'ace'), ('ab', 'ba'),
             ('z' * 60, '')]
    for _ in range(2000):
        la = r.randint(0, 60)
        lb = r.randint(0, 60)
        if r.random() < 0.4:
            a = rstr(r, 'ab', la)
            b = rstr(r, 'ab', lb)
        else:
            a = rstr(r, LOWER, la)
            b = rstr(r, LOWER, lb)
        cases.append((a, b))
    return cases
