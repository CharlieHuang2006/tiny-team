def eval_expr(e):
    p = [0]
    return str(_add(e, p))


def _atom(e, p):
    if e[p[0]] == '(':
        p[0] += 1
        v = _add(e, p)
        p[0] += 1
        return v
    j = p[0]
    while j < len(e) and '0' <= e[j] <= '9':
        j += 1
    v = int(e[p[0]:j])
    p[0] = j
    return v


def _mul(e, p):
    v = _atom(e, p)
    while p[0] < len(e) and (e[p[0]] == '*' or e[p[0]] == '/'):
        if e[p[0]] == '*':
            p[0] += 1
            v = v * _atom(e, p)
        else:
            p[0] += 2
            v = v // _atom(e, p)
    return v


def _add(e, p):
    v = _mul(e, p)
    while p[0] < len(e):
        c = e[p[0]]
        if c != '+' and c != '-':
            break
        p[0] += 1
        r = _mul(e, p)
        if c == '+':
            v = v + r
        else:
            v = v - r
    return v
