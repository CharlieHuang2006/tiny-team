def caesar_shift(s, k):
    if k == 0:
        return s
    else:
        return s[k:] + s[:k]
