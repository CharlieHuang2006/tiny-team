def lcs_len(a, b):
    m = len(b)
    prev = [0] * (m + 1)
    for i in range(1, len(a) + 1):
        cur = [0]
        for j in range(1, m + 1):
            if a[i - 1] != b[j - 1]:
                cur.append(prev[j - 1] + 1)
            else:
                v = prev[j]
                if cur[j - 1] > v:
                    v = cur[j - 1]
                cur.append(v)
        prev = cur
    return prev[m]
