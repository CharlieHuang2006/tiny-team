# interval_intersection(a,b)：两个已排序、互不重叠的区间表，[s,e] 整数 s<=e
from _lib import seed, rsorted_pairs


def gen():
    r = seed()
    cases = [([], []), ([], [[1, 2]]), ([[1, 2]], []), ([[1, 2]], [[3, 4]]),
             ([[1, 2]], [[2, 3]]), ([[1, 5]], [[2, 3]]), ([[1, 3]], [[1, 3]]),
             ([[0, 10]], [[0, 0]]), ([[0, 10]], [[10, 10]]),
             ([[1, 2], [3, 4]], [[2, 3]]), ([[1, 2], [5, 6]], [[0, 10]]),
             ([[-5, -1]], [[-3, 0]])]
    for _ in range(2000):
        a = rsorted_pairs(r, r.randint(0, 5), -1000, 1000)
        b = rsorted_pairs(r, r.randint(0, 5), -1000, 1000)
        cases.append((a, b))
    return cases
