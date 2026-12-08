# edit_distance(a,b)：a、b 只含小写字母，长度各 0..40
from _lib import seed, rstr, LOWER


def gen():
    r = seed()
    cases = [('', ''), ('', 'a'), ('a', ''), ('a', 'a'), ('abc', 'abc'),
             ('abc', 'abd'), ('a' * 40, ''), ('', 'z' * 40), ('a' * 40, 'b' * 40),
             ('kitten', 'sitting'), ('ab', 'ba'), ('a' * 40, 'a' * 39),
             ('z' * 40, 'a' * 40 + 'a')]
    cases.append(('a' * 40, 'a' * 40))
    for _ in range(2000):
        la = r.randint(0, 40)
        lb = r.randint(0, 40)
        if r.random() < 0.4:
            a = rstr(r, 'ab', la)
            b = rstr(r, 'ab', lb)
        else:
            a = rstr(r, LOWER, la)
            b = rstr(r, LOWER, lb)
        cases.append((a, b))
    return cases
