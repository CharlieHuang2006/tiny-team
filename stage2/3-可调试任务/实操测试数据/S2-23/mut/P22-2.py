def swap_case(s):
    lower = 'abcdefghijklmnopqrstuvwxyz'
    upper = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    out = []
    for c in s:
        if c in lower:
            out.append(upper[lower.find(c)])
    return ''.join(out)
