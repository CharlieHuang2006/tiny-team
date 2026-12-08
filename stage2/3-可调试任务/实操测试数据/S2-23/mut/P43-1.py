def remove_outer_parens(s):
    out = []
    depth = 0
    for i in range(len(s) - 1):
        c = s[i]
        if c == '(':
            if depth > 0:
                out.append(c)
            depth += 1
        else:
            depth -= 1
            if depth > 0:
                out.append(c)
    return ''.join(out)
