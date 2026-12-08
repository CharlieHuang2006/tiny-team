# total_covered(intervals)：任意顺序 [s,e] 列表，s<=e 整数；0..100 个
from _lib import seed, rpairs_unsorted


def gen():
    r = seed()
    cases = [([],), ([[4, 4]],), ([[1, 5], [2, 6]],), ([[1, 4], [4, 6]],),
             ([[1, 3]],), ([[1, 2]],), ([[1, 10], [2, 3]],),
             ([[1, 5], [6, 10]],), ([[5, 6], [1, 2]],), ([[0, 0], [1, 1]],),
             ([[-10, 10]],), ([[1, 2], [3, 4], [2, 3]],)]
    for _ in range(2000):
        n = r.randint(0, 20)
        if r.random() < 0.3:
            iv = rpairs_unsorted(r, n, -10, 10)
        else:
            iv = rpairs_unsorted(r, n, -1000, 1000)
        cases.append((iv,))
    return cases
