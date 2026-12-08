def caesar_shift(s, k):
    k = k % 26
    out = []
    for c in s:
        if ord(c) >= 97 and ord(c) <= 122:
            out.append(chr((ord(c) - 97 + k) % 26 + 97))
        else:
            out.append(c)
    return ''.join(out)
