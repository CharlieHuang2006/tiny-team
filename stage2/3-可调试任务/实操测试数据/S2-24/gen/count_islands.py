# count_islands(grid)：矩形 0/1 网格，行 0..30、列 0..30
from _lib import seed


def _grid(r, rows, cols):
    g = []
    for _ in range(rows):
        row = []
        for _ in range(cols):
            row.append(r.randint(0, 1))
        g.append(row)
    return g


def gen():
    r = seed()
    cases = [([],), ([[]],), ([[0]],), ([[1]],), ([[1, 0], [0, 1]],),
             ([[1, 1], [1, 1]],), ([[0, 0], [0, 0]],), ([[1, 1, 1]],),
             ([[1], [1], [1]],), ([[1, 0, 1, 0, 1]],), ([[1] * 30 for _ in range(30)],)]
    for _ in range(2000):
        rows = r.randint(1, 30)
        cols = r.randint(0, 30)
        if r.random() < 0.3:
            rows = r.randint(1, 4)
            cols = r.randint(1, 5)
        cases.append((_grid(r, rows, cols),))
    return cases
