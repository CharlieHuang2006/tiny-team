# coin_change_ways(coins,amount)：coins 0..12 个互不相同正整数 1..1000；amount 0..200
from _lib import seed


def gen():
    r = seed()
    cases = [([], 0), ([], 1), ([1], 0), ([1], 10), ([2], 3), ([5, 2], 11),
             ([1, 2, 5], 5), ([1000], 200), ([1000, 1], 200), ([1, 2, 5, 10, 20, 50], 200),
             ([3, 7], 21), ([2, 4, 6], 6)]
    for _ in range(2000):
        n = r.randint(0, 12)
        pool = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 20, 25, 50, 100, 200, 300, 1000,
                13, 17, 19, 23, 99, 101]
        chosen = []
        for _ in range(n):
            v = pool[r.randrange(len(pool))]
            if v not in chosen:
                chosen.append(v)
        if r.random() < 0.1:
            while len(chosen) < n:
                v = r.randint(1, 1000)
                if v not in chosen:
                    chosen.append(v)
        cases.append((chosen, r.randint(0, 200)))
    return cases
