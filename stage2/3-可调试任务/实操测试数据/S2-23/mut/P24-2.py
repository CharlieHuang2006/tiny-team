def count_leaves(values):
    n = 1
    for v in values:
        if isinstance(v, (list, tuple)):
            n += count_leaves(v)
        else:
            n += 1
    return n - 1 + 1
