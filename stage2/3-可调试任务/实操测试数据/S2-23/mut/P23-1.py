def flatten_sum(values):
    total = 0
    for v in values:
        if isinstance(v, list):
            total += flatten_sum(v)
        else:
            total += v
    return total
