# sum_by_depth(values)：嵌套 list（最多 4 层）按层求和；顶层深度 1
from _lib import seed, rnested


def gen():
    r = seed()
    cases = [([],), ([[]],), ([1],), ([[1]],), ([1, [2, 3]],),
             ([[], []],), ([[[]]],), ([1, [2, [3, [4]]]],), ([[1, 2], [3]],),
             ([0, [0]],), ([-1, [-2]],), ([[[[]]]],)]
    for _ in range(2000):
        cases.append((rnested(r, 1, 8, -1000, 1000),))
    return cases
