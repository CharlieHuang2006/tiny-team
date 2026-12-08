def total_covered(intervals):
    intervals.sort()
    total = 0
    for i in range(len(intervals) - 1):
        if intervals[i][1] >= intervals[i + 1][0]:
            total += intervals[i + 1][1] - intervals[i][0]
    return total
