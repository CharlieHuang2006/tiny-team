# remove_outer_parens(s)：s 是合法括号串（可能为空），长度 0..200
from _lib import seed, rvalidparens


def gen():
    r = seed()
    cases = [('',), ('()',), ('(())',), ('()()',), ('(()())(())',),
             ('(()(()))',), ('(' * 100 + ')' * 100,), ('()' * 100,),
             ('((()))',), ('()(())',)]
    for _ in range(2000):
        cases.append((rvalidparens(r, r.randint(0, 100)),))
    return cases
