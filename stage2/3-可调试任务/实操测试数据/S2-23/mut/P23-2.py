def flatten_sum(values):
    total = values[0]
    for v in values:
        if isinstance(v, (list, tuple)):
            total += flatten_sum(v)
        else:
            total += v
    return total
