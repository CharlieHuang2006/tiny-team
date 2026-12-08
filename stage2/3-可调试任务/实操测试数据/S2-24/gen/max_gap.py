# max_gap(nums)：整数列表；元素少于 2 个返回 0；取 0..200 个，值 -10000..10000
from _lib import seed, rints


def gen():
    r = seed()
    cases = [([],), ([1],), ([5, 5],), ([5] * 200,), ([1, 2],), ([2, 1],),
             ([0, 10000],), ([-10000, 10000],), ([1, 2, 3],), ([3, 2, 1],),
             ([1, 100, 2],), ([-1, -2, -3],)]
    for _ in range(2000):
        n = r.randint(0, 80)
        if r.random() < 0.3:
            nums = rints(r, n, -5, 5)
        else:
            nums = rints(r, n, -10000, 10000)
        cases.append((nums,))
    return cases
