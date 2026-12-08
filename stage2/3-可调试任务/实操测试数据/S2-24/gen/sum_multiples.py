# sum_multiples(n,k)：n<=0 或 k<=0 返回 0；取 n -20..2000，k -20..50
from _lib import seed


def gen():
    r = seed()
    cases = [(0, 1), (0, 5), (10, 0), (10, -1), (-5, 2), (1, 1), (1, 2),
             (10, 1), (10, 2), (10, 3), (100, 7), (2000, 1), (2000, 50),
             (2000, 49), (7, 7), (6, 7), (9, 3)]
    for _ in range(2000):
        x = r.random()
        if x < 0.2:
            cases.append((r.randint(-20, 0), r.randint(-20, 50)))
        elif x < 0.5:
            cases.append((r.randint(1, 100), r.randint(1, 20)))
        else:
            cases.append((r.randint(1, 2000), r.randint(-5, 50)))
    return cases
