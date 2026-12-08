def total_covered(intervals):
    total = 0
    for it in intervals:
        total += it[1] - it[0]
    return total
