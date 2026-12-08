def interval_intersection(a, b):
    if len(a) == 0 or len(b) == 0:
        return []
    a1, a2 = sorted(a)
    b1, b2 = sorted(b)
    start1, end1 = a1[0], a1[-1]
    start2, end2 = b1[0], b2[-1]
    if start1 > end2 or start2 > end1:
        return []
    return [max(start1, start2), min(end1, end2)]