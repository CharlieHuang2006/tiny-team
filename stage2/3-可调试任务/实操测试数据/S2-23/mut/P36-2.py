def merge_intervals(intervals):
    rows = []
    for it in intervals:
        rows.append([it[0], it[1]])
    i = 1
    while i < len(rows):
        cur = rows[i]
        j = i - 1
        while j >= 0 and rows[j][0] > cur[0]:
            rows[j + 1] = rows[j]
            j -= 1
        rows[j + 1] = cur
        i += 1
    out = [[rows[0][0], rows[0][1]]]
    i = 1
    while i < len(rows):
        r = rows[i]
        last = out[len(out) - 1]
        if last[1] >= r[0]:
            if r[1] > last[1]:
                last[1] = r[1]
        else:
            out.append([r[0], r[1]])
        i += 1
    return out
