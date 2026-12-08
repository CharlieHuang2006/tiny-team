def count_leaves(n):
    return sum(1 for i in n if isinstance(i, int))
