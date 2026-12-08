# max_subarray_sum(nums)：整数列表 0..200 个，值 -10000..10000
from _lib import seed, rints


def gen():
    r = seed()
    cases = [([],), ([1],), ([-1],), ([-5, -2, -9],), ([1, 2, 3],),
             ([-2, 1, -3, 4, -1, 2, 1, -5, 4],), ([0],), ([0, 0],),
             ([10000] * 200,), ([-10000] * 200,), ([1, -1, 1, -1],),
             ([-1, 0, -2],), ([5, -10, 5],)]
    for _ in range(2000):
        n = r.randint(0, 80)
        if r.random() < 0.35:
            nums = rints(r, n, -5, 5)
        elif r.random() < 0.5:
            nums = rints(r, n, -5, 0)
        else:
            nums = rints(r, n, -10000, 10000)
        cases.append((nums,))
    return cases
