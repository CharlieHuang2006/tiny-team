def merge_intervals(intervals):
    rows = []
    for it in intervals:
        rows.append([it[0], it[1]])
    out = []
    for r in rows:
        if len(out) > 0 and out[len(out) - 1][1] >= r[0]:
            if r[1] > out[len(out) - 1][1]:
                out[len(out) - 1][1] = r[1]
        else:
            out.append([r[0], r[1]])
    return out
