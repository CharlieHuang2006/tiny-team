def swap_case(s):
    lower = 'abcdefghijklmnopqrstuvwxyz'
    upper = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    out = []
    for c in s:
        if c in lower:
            out.append(upper[lower.find(c) + 1])
        elif c in upper:
            out.append(lower[upper.find(c)])
        else:
            out.append(c)
    return ''.join(out)
