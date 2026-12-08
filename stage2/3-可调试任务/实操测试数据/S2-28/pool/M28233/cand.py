def total_covered(intervals):
    intervals.sort()
    total = 0
    for i in range(len(intervals) - 1):
        start1 = intervals[i][0]
        end1 = intervals[i][1]
        start2 = intervals[i+1][0]
        end2 = intervals[i+1][1]
        if end1 >= start2 or end2 >= start1:
            total += end2 - start1
    return total