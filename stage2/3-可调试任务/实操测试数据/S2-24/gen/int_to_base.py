# int_to_base(n,base)：|n| <= 10**6，base 2..36
from _lib import seed


def gen():
    r = seed()
    cases = [(0, 2), (0, 10), (0, 36), (1, 2), (-1, 2), (1, 10), (-1, 10),
             (10, 2), (-10, 2), (255, 16), (-255, 16), (35, 36), (36, 36),
             (1000000, 2), (-1000000, 2), (1000000, 36), (-1000000, 36), (7, 8)]
    for _ in range(2000):
        n = r.randint(-1000000, 1000000)
        if r.random() < 0.05:
            n = r.choice([1000000, -1000000, 0, 1, -1])
        cases.append((n, r.randint(2, 36)))
    return cases
