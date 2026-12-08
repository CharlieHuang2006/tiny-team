# count_primes_below(n)：n 整数；spec 只说 n<3 -> 0，取 -10..5000
from _lib import seed


def gen():
    r = seed()
    cases = [(-5,), (0,), (1,), (2,), (3,), (4,), (5,), (10,), (100,), (1000,),
             (5000,), (3000,), (97,), (98,)]
    for _ in range(2000):
        if r.random() < 0.2:
            cases.append((r.randint(-10, 2),))
        elif r.random() < 0.6:
            cases.append((r.randint(3, 200),))
        else:
            cases.append((r.randint(3, 3000),))
    return cases
