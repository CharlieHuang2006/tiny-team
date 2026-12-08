# longest_common_prefix(words)：words 0..50 个，每个只含小写字母，长度 0..100
from _lib import seed, rstr, LOWER


def gen():
    r = seed()
    cases = [([],), ([''],), (['', 'a'],), (['a'],), (['abc'],), (['abc', 'abd'],),
             (['abc', 'ab'],), (['ab', 'abc'],), (['a', 'b'],), (['abc', 'abc'],),
             (['a' * 100, 'a' * 99],), (['a' * 100, 'a' * 100],),
             (['abc', '', 'abd'],)]
    for _ in range(2000):
        n = r.randint(0, 50)
        words = []
        prefix = rstr(r, 'abc', r.randint(0, 6))
        for _ in range(n):
            if r.random() < 0.25:
                words.append(prefix + rstr(r, LOWER, r.randint(0, 20)))
            else:
                words.append(rstr(r, LOWER, r.randint(0, 100)))
        cases.append((words,))
    return cases
