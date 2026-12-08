def interval_intersection(a, b):
    out = []
    i = 0
    j = 0
    while i < len(a) and j < len(b):
        s = a[i][0]
        if b[j][0] > s:
            s = b[j][0]
        e = a[i][1]
        if b[j][0] < e:
            e = b[j][0]
        if s <= e:
            out.append([s, e])
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out
