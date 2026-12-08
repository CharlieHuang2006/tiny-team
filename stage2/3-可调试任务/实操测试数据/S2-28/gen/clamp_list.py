# clamp_list(nums,lo,hi)：nums 0..200 个整数（-10000..10000），lo/hi 整数（含 lo>hi 的顺序执行情形）
from _lib import seed, rints


def gen():
    r = seed()
    cases = [([], 0, 10), ([1], 0, 10), ([5], 5, 5), ([-5], 0, 10), ([100], 0, 10),
             ([0, 1, 2], 1, 1), ([3, 1, 2], 2, 2), ([1, 2, 3], 10, 0)]
    for _ in range(2000):
        nums = rints(r, r.randint(0, 200), -10000, 10000)
        lo = r.randint(-10000, 10000)
        if r.random() < 0.15:
            hi = r.randint(-10000, lo - 1)
        else:
            hi = r.randint(lo, 10000)
        cases.append((nums, lo, hi))
    return cases
