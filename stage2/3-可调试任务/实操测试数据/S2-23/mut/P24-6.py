def count_leaves(values):
    n = 0
    for v in values:
        if isinstance(v, (list, tuple)):
            n += count_leaves(v)
        else:
            n += len(values)
    return n
