# second_largest(nums)：整数列表 0..200 个，值 -10000..10000
from _lib import seed, rints


def gen():
    r = seed()
    cases = [([],), ([1],), ([5, 5],), ([5, 5, 5],), ([1, 2],), ([2, 1],),
             ([3, 1, 2],), ([1, 3, 2],), ([2, 3, 1],), ([3, 3, 2],),
             ([2, 3, 3],), ([-1, -2],), ([-2, -1],), ([0, -1],),
             ([5] * 100 + [4],), ([4] + [5] * 100,), ([10000, -10000],)]
    for _ in range(2000):
        n = r.randint(0, 80)
        if r.random() < 0.35:
            nums = rints(r, n, -5, 5)
        else:
            nums = rints(r, n, -10000, 10000)
        cases.append((nums,))
    return cases
