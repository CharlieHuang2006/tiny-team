def sum_by_depth(values):
    if len(values) == 0:
        return []
    total = 0
    for v in values:
        total += v
    return [total]
