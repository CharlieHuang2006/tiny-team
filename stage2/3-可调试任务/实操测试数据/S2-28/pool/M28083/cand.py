def lcs_len(a, b):
    if len(a) == 0 or len(b) == 0:
        return 0
    if a == b:
        return len(a)
    if a < b:
        a, b = b, a
    len_lcs = 0
    for i in range(1, len(b) + 1):
        if a[i] == b[i - 1]:
            len_lcs += 1
    return len_lcs
