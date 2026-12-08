# digit_sum(n)：整数（先取绝对值），取 -2**31+1..2**31-1
from _lib import seed


def gen():
    r = seed()
    cases = [(0,), (-0,), (1,), (-1,), (9,), (10,), (12345,), (-987,),
             (2 ** 31 - 1,), (-(2 ** 31) + 1,), (1000000000,), (999999999,)]
    for _ in range(2000):
        x = r.random()
        if x < 0.25:
            cases.append((r.randint(-100, 100),))
        elif x < 0.6:
            cases.append((r.randint(-100000, 100000),))
        else:
            cases.append((r.randint(-(2 ** 31) + 1, 2 ** 31 - 1),))
    return cases
