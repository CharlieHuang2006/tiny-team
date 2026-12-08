def remove_outer_parens(s):
    if len(s) <= 2:
        return s
    i = 1
    while i < len(s) - 1 and s[i] == '(' and s[i + 1] == ')':
        i += 2
    return s[i:1:-1] + s[1:-1]
