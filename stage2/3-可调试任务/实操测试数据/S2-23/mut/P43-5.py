def remove_outer_parens(s):
    out = []
    for c in s:
        if c != '(' and c != ')':
            out.append(c)
    return ''.join(out)
