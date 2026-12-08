# count_divisors(n)：正整数 n（spec 只写“正整数”，另按边界 n<=0 -> 0），取 -100..10**6
from _lib import seed


def gen():
    r = seed()
    cases = [(0,), (-1,), (-100,), (1,), (2,), (4,), (6,), (36,), (97,), (100,),
             (1000000,), (999983,), (72,), (128,), (1 << 20,)]
    for _ in range(2000):
        if r.random() < 0.3:
            cases.append((r.randint(-100, 0),))
        elif r.random() < 0.5:
            cases.append((r.randint(1, 1000),))
        else:
            cases.append((r.randint(1, 1000000),))
    return cases
