# max_depth(values)：嵌套 list（最多 4 层）；整数深度 0，空容器深度 1
from _lib import seed, rnested


def gen():
    r = seed()
    cases = [([],), ([1],), ([[1]],), ([[[1]]],), ([[[[1]]]],), ([[[]]],),
             ([1, [2]],), ([[], []],), ([[], [1]],), ([1, 2, 3],),
             ([[1, 2], [3]],), ([[[]], [[[1]]]],)]
    for _ in range(2000):
        cases.append((rnested(r, 1, 6, -1000, 1000),))
    return cases
