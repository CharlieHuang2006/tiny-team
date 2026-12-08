def max_depth(lst):
    max_depth = 0
    for x in lst:
        if isinstance(x, list):
            max_depth = max(max_depth, max_depth(lst))
        else:
            max_depth = max(max_depth, 1)
    return max_depth
