def remove_outer_parens(s):
    if s[0] != '(':
        return s
    out = []
    depth = 0
    for c in s:
        if c == '(':
            if depth > 0:
                out.append(c)
            depth += 1
        else:
            depth -= 1
            if depth > 0:
                out.append(c)
    return ''.join(out)
