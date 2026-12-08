def lcs_len(a, b):
    if not a or not b:
        return 0
    if a[0] == b[0]:
        return 1 + lcs_len(a[1:], b[1:])
    else:
        return max(lcs_len(a[1:], b), lcs_len(a, b[1:]))
