def lcs_len(a, b):
    if len(a) == 0 or len(b) == 0:
        return 0
    if a[0] == b[0]:
        return 1 + lcs_len(a[1:], b[1:])
    else:
        return max(lcs_len(a, b[1:]), lcs_len(a[1:], b))
