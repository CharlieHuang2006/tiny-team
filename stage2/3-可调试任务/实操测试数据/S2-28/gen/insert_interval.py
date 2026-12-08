# insert_interval(intervals,new_interval)：intervals 已按 start 严格升序、互不相接；[s,e] 整数 s<=e
from _lib import seed, rsorted_pairs


def gen():
    r = seed()
    cases = [([], [1, 2]), ([], [5, 5]), ([[1, 2]], [4, 5]), ([[1, 2]], [0, 0]),
             ([[1, 2]], [1, 2]), ([[1, 5]], [2, 3]), ([[1, 2], [4, 5]], [2, 4]),
             ([[1, 2], [4, 5]], [3, 3]), ([[1, 2], [5, 6]], [3, 4]),
             ([[0, 0], [10, 10]], [3, 7]), ([[1, 2], [3, 4], [5, 6]], [2, 5]),
             ([[-5, -3]], [-4, 0])]
    for _ in range(2000):
        iv = rsorted_pairs(r, r.randint(0, 8), -1000, 1000)
        s = r.randint(-1000, 1000)
        e = r.randint(s, 1000)
        cases.append((iv, [s, e]))
    return cases
