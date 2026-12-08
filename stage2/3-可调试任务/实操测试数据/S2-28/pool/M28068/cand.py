def count_leaves(lst):
    count = 0
    for x in lst:
        if isinstance(x, list):
            count += count_leaves(x)
        else:
            count += 1
    return count
