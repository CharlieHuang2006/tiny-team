# int_to_roman(n)：n 整数 1..3999
from _lib import seed


def gen():
    r = seed()
    cases = [(1,), (4,), (5,), (9,), (10,), (40,), (50,), (90,), (100,), (400,),
             (500,), (900,), (1000,), (3999,), (3998,), (3888,), (2024,), (444,)]
    for _ in range(2000):
        cases.append((r.randint(1, 3999),))
    return cases
