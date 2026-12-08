# roman_to_int(s)：只含大写 I V X L C D M，长度 1..15，一定是 1..3999 的合法标准写法
from _lib import seed, int_to_roman


def gen():
    r = seed()
    cases = [('I',), ('V',), ('X',), ('L',), ('C',), ('D',), ('M',), ('IV',),
             ('IX',), ('XL',), ('XC',), ('CD',), ('CM',), ('MMMCMXCIX',),
             ('MMXXIV',), ('MCMXCIV',), ('XXXIX',), ('XLII',)]
    for _ in range(2000):
        cases.append((int_to_roman(r.randint(1, 3999)),))
    return cases
