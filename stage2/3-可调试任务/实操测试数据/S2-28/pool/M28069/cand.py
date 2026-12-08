def count_leaves(s):
    total = 0
    for x in s:
        if isinstance(x, list):
            total += len(x)
        else:
            total += x
    return total
