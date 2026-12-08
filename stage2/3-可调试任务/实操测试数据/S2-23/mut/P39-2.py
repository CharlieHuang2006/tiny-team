def total_covered(intervals):
    rows = []
    for it in intervals:
        rows.append([it[0], it[1]])
    rows.sort()
    cur = [rows[0][0], rows[0][1]]
    total = 0
    i = 1
    while i < len(rows):
        r = rows[i]
        if r[0] <= cur[1]:
            if r[1] > cur[1]:
                cur[1] = r[1]
        else:
            total += cur[1] - cur[0]
            cur = [r[0], r[1]]
        i += 1
    total += cur[1] - cur[0]
    return total
