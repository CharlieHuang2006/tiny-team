def remove_outer_parens(s):
    while len(s) >= 2 and s[0] == '(' and s[-1] == ')':
        s = s.replace('(())', '()')
        s = s[1:-1]
    return s
