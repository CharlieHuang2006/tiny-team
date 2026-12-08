# spiral_order(matrix)：矩形整数矩阵，行 0..20、列 0..20，元素 -1000..1000
from _lib import seed, rmatrix


def gen():
    r = seed()
    cases = [([],), ([[]],), ([[1]],), ([[1, 2]],), ([[1], [2]],),
             ([[1, 2], [3, 4]],), ([[1, 2, 3]],), ([[1], [2], [3]],),
             ([[1, 2], [3, 4], [5, 6]],), ([[0] * 20 for _ in range(20)],),
             ([[-1000, 1000]],), ([[1, 2, 3], [4, 5, 6]],)]
    for _ in range(2000):
        rows = r.randint(1, 20)
        cols = r.randint(0, 20)
        if r.random() < 0.3:
            rows = r.randint(1, 4)
            cols = r.randint(1, 4)
        cases.append((rmatrix(r, rows, cols, -1000, 1000),))
    return cases
