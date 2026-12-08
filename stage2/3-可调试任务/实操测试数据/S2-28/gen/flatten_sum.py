# flatten_sum(values)：嵌套 list（最多 4 层）整数求和；顶层 0..64 项
from _lib import seed, rnested


def gen():
    r = seed()
    cases = [([],), ([[]],), ([[], []],), ([0],), ([-1],), ([1, [2, 3]],),
             ([[[[1]]]],), ([[[[-5]]]],), ([1, [2, [3, [4]]]],),
             ([1000] * 64,), ([-1000] * 64,)]
    for _ in range(2000):
        cases.append((rnested(r, 1, 8, -1000, 1000),))
    return cases
