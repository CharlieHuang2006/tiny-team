# title_words(s)：单空格分隔（词间恰好 1 个空格，无首尾空格），每个词只含字母，长度 0..200
from _lib import seed, rstr, LETTERS, LOWER


def gen():
    r = seed()
    cases = [('',), ('a',), ('A',), ('hELLo wORLD',), ('a b',), ('abc',),
             ('ABC',), ('aBc dEf',), ('a' * 200,), ('hello world foo',),
             ('x' * 100 + ' ' + 'Y' * 99,), ('ZZ zz',), ('aa AA',)]
    for _ in range(2000):
        total = r.randint(0, 200)
        if total == 0:
            cases.append(('',))
            continue
        words = []
        used = 0
        while used < total:
            room = total - used
            if words:
                if room < 2:
                    break
                used += 1
                room = total - used
            wl = r.randint(1, room)
            alpha = LETTERS if r.random() < 0.5 else LOWER
            words.append(rstr(r, alpha, wl))
            used += wl
            if len(words) > 60:
                break
        cases.append((' '.join(words),))
    return cases
