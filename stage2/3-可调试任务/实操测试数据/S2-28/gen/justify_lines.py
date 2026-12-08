# justify_lines(words,width)：words 非空字符串列表 0..40 个，每词小写 1..width；width 5..80
from _lib import seed, rstr, LOWER


def gen():
    r = seed()
    cases = [([], 5), (['a'], 5), (['ab'], 80), (['a', 'b'], 5), (['a', 'b', 'c'], 5),
             (['ab', 'cd'], 5), (['abc', 'de', 'f'], 5), (['a'], 80),
             (['a' * 80], 80), (['a' * 40, 'b' * 40], 80),
             (['a', 'bb', 'ccc'], 10), (['xxxx', 'yy', 'z'], 6)]
    for _ in range(2000):
        width = r.randint(5, 80)
        n = r.randint(0, 40)
        words = []
        for _ in range(n):
            words.append(rstr(r, LOWER, r.randint(1, width)))
        cases.append((words, width))
    return cases
