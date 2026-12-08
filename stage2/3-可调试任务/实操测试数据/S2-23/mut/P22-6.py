def swap_case(s):
    lower = 'abcdefghijklmnopqrstuvwxyz'
    upper = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    out = []
    for c in s:
        if c in lower:
            out.append(lower[lower.find(c)])
        elif c in upper:
            out.append(upper[upper.find(c)])
        else:
            out.append(c)
    return ''.join(out)
