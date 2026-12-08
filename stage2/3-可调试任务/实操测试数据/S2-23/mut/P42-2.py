def min_add_to_valid(s):
    depth = 0
    add = 0
    for c in s:
        if c == '(':
            depth += 1
        elif depth > 0:
            depth += 1
        else:
            add += 1
    return add + depth
