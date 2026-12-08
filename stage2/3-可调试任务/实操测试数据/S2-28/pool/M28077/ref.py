def sum_by_depth(values):
    if len(values) == 0:
        return []
    sums = []
    add_depth(values, 1, sums)
    return sums


def add_depth(values, level, sums):
    while len(sums) < level:
        sums.append(0)
    for v in values:
        if isinstance(v, (list, tuple)):
            add_depth(v, level + 1, sums)
        else:
            sums[level - 1] += v
