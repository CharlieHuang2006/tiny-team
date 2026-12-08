# longest_word(s)：单空格分隔（词间恰好 1 个空格，无首尾空格），长度 0..200
from _lib import seed, rstr, LOWER


def gen():
    r = seed()
    cases = [('',), ('a',), ('ab c',), ('a bc',), ('aa bb',), ('abc def gh',),
             ('a' * 200,), ('a b',), ('aa bb',), ('ab cd ef',),
             ('x' * 50 + ' ' + 'y' * 49,), ('yz ab',), ('zz yz',)]
    for _ in range(2000):
        total = r.randint(0, 200)
        if total == 0:
            cases.append(('',))
            continue
        words = []
        used = 0
        while used < total:
            room = total - used
            wl = r.randint(1, room)
            if words:
                if wl + 1 > room:
                    break
                used += 1
                if used >= total:
                    break
                wl = r.randint(1, total - used)
            words.append(rstr(r, 'abc' if r.random() < 0.5 else LOWER, wl))
            used += wl
            if len(words) > 60:
                break
        cases.append((' '.join(words),))
    return cases
