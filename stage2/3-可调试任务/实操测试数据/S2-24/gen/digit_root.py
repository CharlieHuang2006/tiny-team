# digit_root(n)：整数（负数按绝对值），取 -2**31+1..2**31-1
from _lib import seed


def gen():
    r = seed()
    cases = [(0,), (1,), (9,), (10,), (18,), (99,), (100,), (99999,), (-123,),
             (-9,), (2 ** 31 - 1,), (-(2 ** 31) + 1,), (999999999,)]
    for _ in range(2000):
        x = r.random()
        if x < 0.25:
            cases.append((r.randint(-100, 100),))
        elif x < 0.6:
            cases.append((r.randint(-100000, 100000),))
        else:
            cases.append((r.randint(-(2 ** 31) + 1, 2 ** 31 - 1),))
    return cases
