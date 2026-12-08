# longest_valid_parens(s)：s 只含 ( )，长度 0..200，整串不一定合法
from _lib import seed, rstr


def gen():
    r = seed()
    cases = [('',), ('(',), (')',), ('()',), ('(())',), ('()()',), (')(',),
             ('(()',), ('())',), ('(' * 200,), (')' * 200,), ('()' * 100,),
             ('(()())',), (')()())',), ('()(()',)]
    for _ in range(2000):
        n = r.randint(0, 200)
        if r.random() < 0.45:
            # 偏多左括号
            s = rstr(r, '(()', n)
        elif r.random() < 0.5:
            s = rstr(r, '()', n) if r.random() < 0.5 else rstr(r, '())', n)
        else:
            s = rstr(r, '()', n)
        cases.append((s,))
    return cases
