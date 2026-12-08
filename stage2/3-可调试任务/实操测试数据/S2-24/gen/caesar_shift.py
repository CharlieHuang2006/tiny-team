# caesar_shift(s,k)：s 长度 0..200（小写字母会被移，其余不变），k 任意整数（先 mod 26）
from _lib import seed, LETTERS, DIGITS, PUNCT, rstr


def gen():
    r = seed()
    cases = [('', 0), ('xyz', 3), ('abc', -1), ('abc', 0), ('ABC', 3), ('a', 25),
             ('a', 26), ('a', -26), ('z', 1), ('Zz', 1), ('a b!', 1), ('123', 5)]
    alpha = LETTERS + DIGITS + PUNCT
    for _ in range(2000):
        n = r.randint(0, 200)
        if r.random() < 0.5:
            s = rstr(r, LETTERS, n)
        else:
            s = rstr(r, alpha, n)
        cases.append((s, r.randint(-1000, 1000)))
    return cases
