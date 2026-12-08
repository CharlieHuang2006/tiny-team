def remove_outer_parens(s):
    if len(s) < 2:
        return ''
    return s[1:-1]
