def lcs_len(a, b):
    limit = len(a)
    if len(b) < limit:
        limit = len(b)
    count = 0
    for i in range(limit):
        if a[i] == b[i]:
            count += 1
    return count
