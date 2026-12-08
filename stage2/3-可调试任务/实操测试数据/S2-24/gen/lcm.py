# lcm(a,b)：正整数；a 或 b <= 0 返回 0。取 -20..1000
from _lib import seed


def gen():
    r = seed()
    cases = [(0, 5), (5, 0), (-1, 5), (5, -1), (-3, -4), (1, 1), (7, 7), (2, 3),
             (4, 6), (12, 18), (1000, 999), (1000, 1000), (6, 4), (1, 1000)]
    for _ in range(2000):
        if r.random() < 0.25:
            cases.append((r.randint(-20, 0), r.randint(-20, 1000)))
        else:
            cases.append((r.randint(1, 1000), r.randint(1, 1000)))
    return cases
