def interval_intersection(a, b):
    res = []
    for i in range(len(a)):
        for j in range(len(b)):
            if a[i][0] <= b[j][0] and a[i][1] >= b[j][1]:
                res.append([max(a[i][0], b[j][0]), min(a[i][1], b[j][1])])
    return res
