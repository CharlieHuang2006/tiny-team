# eval_expr(expr)：只含 0-9 + - * // ( )，长度 1..120，括号配对，// 左操作数非负、右操作数 >0
from _lib import seed


def _tree(r, depth):
    # 返回 (expr, 值)，括号全加时按 Python 语义求值安全
    if depth <= 0 or r.random() < 0.3:
        n = r.randint(0, 99)
        return str(n), n
    left, lv = _tree(r, depth - 1)
    op = r.choice(['+', '-', '*', '//', '+', '-', '*'])
    right, rv = _tree(r, depth - 1)
    if op == '//':
        right = str(r.randint(1, 20))
        rv = int(right)
        if lv < 0:
            op = '+'
    if op == '+':
        v = lv + rv
    elif op == '-':
        v = lv - rv
    elif op == '*':
        v = lv * rv
    else:
        v = lv // rv
    return '(' + left + op + right + ')', v


def _flat(r):
    # 不加括号的同级/混合链，按 Python 优先级从左到右算好值
    v = r.randint(0, 99)
    parts = [str(v)]
    for _ in range(r.randint(1, 5)):
        op = r.choice(['+', '-', '*', '//'])
        if op == '//':
            if v < 0:
                op = '+'
            else:
                d = r.randint(1, 9)
                parts.append('//')
                parts.append(str(d))
                v = v // d
                continue
        n = r.randint(0, 99)
        if op == '+':
            v = v + n
        elif op == '-':
            v = v - n
        else:
            v = v * n
        parts.append(op)
        parts.append(str(n))
    return ''.join(parts), v


def _make(r):
    while True:
        if r.random() < 0.5:
            e, _v = _tree(r, r.randint(1, 4))
        else:
            e, _v = _flat(r)
            if r.random() < 0.4:
                e = '(' + e + ')'
        if 1 <= len(e) <= 120:
            return e


def gen():
    r = seed()
    cases = [('0',), ('7',), ('99',), ('1+2',), ('10-3-4',), ('100//10//2',),
             ('2*3+4',), ('2+3*4',), ('(2+3)*4',), ('1-2*3',), ('((0))',),
             ('100//(2+3)',), ('9-9',), ('1-2-3-4',), ('2*2*2*2*2',),
             ('(' + '1+' * 59 + '1)',), ('1' * 3 + '*' + '1' * 50,)]
    for _ in range(2000):
        cases.append((_make(r),))
    return cases
