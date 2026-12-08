def caesar_shift(s, k):
    k = k % 26
    lower = 'abcdefghijklmnopqrstuvwxyz'
    upper = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    out = []
    for c in s:
        pos = upper.find(c)
        if pos >= 0:
            out.append(lower[(pos + k) % 26])
        else:
            out.append(c)
    return ''.join(out)
