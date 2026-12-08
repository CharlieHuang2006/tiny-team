def max_depth(values):
    return container_depth(values)


def container_depth(values):
    if len(values) == 0:
        return 1
    best = 0
    for v in values:
        if isinstance(v, (list, tuple)):
            d = container_depth(v)
        else:
            d = 1
        if d > best:
            best = d
    return best + 1
