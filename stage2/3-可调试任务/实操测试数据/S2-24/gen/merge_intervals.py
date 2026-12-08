# merge_intervals(intervals)：任意顺序的 [s,e] 列表，s<=e 整数；0..100 个
from _lib import seed, rpairs_unsorted


def gen():
    r = seed()
    cases = [([],), ([[1, 2]],), ([[1, 2], [2, 3]],), ([[1, 4], [4, 6]],),
             ([[1, 10], [2, 3]],), ([[5, 6], [1, 2]],), ([[1, 2], [4, 5]],),
             ([[4, 4]],), ([[1, 3], [2, 6], [8, 10], [15, 18]],),
             ([[0, 0], [0, 0]],), ([[-5, -3], [-4, 0]],),
             ([[1, 2], [3, 4], [2, 3]],), ([[1, 1], [1, 1], [2, 2]],)]
    for _ in range(2000):
        n = r.randint(0, 20)
        if r.random() < 0.3:
            iv = rpairs_unsorted(r, n, -10, 10)
        else:
            iv = rpairs_unsorted(r, n, -1000, 1000)
        cases.append((iv,))
    return cases
