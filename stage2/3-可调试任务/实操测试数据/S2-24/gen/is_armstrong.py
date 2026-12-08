# is_armstrong(n)：n 整数，负数一律 False；取 -1000..100000，另加已知用例
from _lib import seed


def gen():
    r = seed()
    cases = [(0,), (1,), (2,), (9,), (10,), (100,), (153,), (370,), (371,),
             (407,), (9474,), (1634,), (9475,), (99999,), (-153,), (-1,),
             (8208,), (1635,)]
    for _ in range(2000):
        x = r.random()
        if x < 0.3:
            cases.append((r.randint(-1000, 1000),))
        else:
            cases.append((r.randint(0, 100000),))
    return cases
