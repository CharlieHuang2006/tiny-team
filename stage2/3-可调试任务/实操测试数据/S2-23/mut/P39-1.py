def total_covered(intervals):
    rows = []
    for it in intervals:
        rows.append([it[0], it[1]])
    rows.sort()
    total = 0
    cur = None
    for r in rows:
        if cur is None:
            cur = [r[0], r[1]]
        elif r[0] <= cur[1]:
            if r[1] > cur[1]:
                cur[1] = r[1]
        else:
            total += cur[1] - cur[0] + 1
            cur = [r[0], r[1]]
    if cur is not None:
        total += cur[1] - cur[0] + 1
    return total
