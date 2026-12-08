# lis_len(nums)：整数列表 0..200 个，值 -10000..10000
from _lib import seed, rints


def gen():
    r = seed()
    cases = [([],), ([1],), ([2, 2],), ([5, 5, 5],), ([1, 2, 3, 4, 5],),
             ([5, 4, 3, 2, 1],), ([1, 3, 2, 4],), ([2, 1, 3],),
             (list(range(200)),), (list(range(200, 0, -1)),), ([1] * 200,),
             ([-5, -4, -3],), ([0, 0, 1],), ([3, 1, 2],)]
    for _ in range(2000):
        n = r.randint(0, 80)
        if r.random() < 0.35:
            nums = rints(r, n, -5, 5)
        else:
            nums = rints(r, n, -10000, 10000)
        cases.append((nums,))
    return cases
