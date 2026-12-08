def insert_interval(intervals, new_interval):
    if len(intervals) == 0:
        return []
    out = []
    s = new_interval[0]
    e = new_interval[1]
    placed = False
    for it in intervals:
        a = it[0]
        b = it[1]
        if b < s:
            out.append([a, b])
        elif e < a:
            if not placed:
                out.append([s, e])
                placed = True
            out.append([a, b])
        else:
            if a < s:
                s = a
            if b > e:
                e = b
    if not placed:
        out.append([s, e])
    return out
