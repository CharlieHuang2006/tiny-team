# simplify_path(path)：以 / 开头，长度 1..200，字符来自小写字母/数字/点/斜杠
from _lib import seed, rstr


def gen():
    r = seed()
    cases = [('/',), ('//',), ('/../',), ('/home/',), ('/home',), ('/a/./b/../../c/',),
             ('/...',), ('/a//b',), ('/A',), ('/a/../..',), ('/./',), ('/a/b/c',),
             ('/..',), ('/a/../../b',), ('/1/2',)]
    for _ in range(2000):
        n = r.randint(1, 200)
        s = '/'
        # 逐段拼接，控制总长 <= 200
        segs = []
        while len(s) < 200:
            seg = ['', '', 'a', 'b', 'cd', '.', '..', '...', '1', 'x9'][r.randrange(10)]
            add = seg + '/'
            if len(s) + len(add) > 200:
                break
            s = s + add
            segs.append(seg)
            if len(segs) > 60:
                break
        cases.append((s,))
    return cases
