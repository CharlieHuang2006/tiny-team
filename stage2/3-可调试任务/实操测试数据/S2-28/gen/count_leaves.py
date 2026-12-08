# count_leaves(values)：嵌套 list（最多 4 层）里的整数叶子计数；顶层列表 0..64 项
from _lib import seed, rnested


def gen():
    r = seed()
    cases = [([],), ([[]],), ([1],), ([[1]],), ([[[]]],), ([1, [2, [3, [4]]]],),
             ([[], [], []],), ([[1, 2], [3, [4, 5]]],), ([[] for _ in range(10)],)]
    for _ in range(2000):
        cases.append((rnested(r, 1, 8, -1000, 1000),))
    return cases
