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
    out = []
    for r in rows:
        if len(out) > 0 and out[len(out) - 1][1] >= r[0]:
            if r[1] < out[len(out) - 1][1]:
                out[len(out) - 1][1] = r[1]
        else:
            out.append([r[0], r[1]])
    return out
