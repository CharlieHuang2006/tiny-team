def edit_distance(a, b):
    n = len(a)
    m = len(b)
    if n == 0 or m == 0:
        return 0
    prev = list(range(m + 1))
    for i in range(1, n + 1):
        cur = [i]
        for j in range(1, m + 1):
            if a[i - 1] == b[j - 1]:
                cur.append(prev[j - 1])
            else:
                v = prev[j - 1]
                if prev[j] < v:
                    v = prev[j]
                if cur[j - 1] < v:
                    v = cur[j - 1]
                cur.append(v + 1)
        prev = cur
    return prev[m]
