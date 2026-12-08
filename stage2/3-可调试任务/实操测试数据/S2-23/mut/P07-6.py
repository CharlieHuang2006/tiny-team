def digit_root(n):
    if n < 0:
        n = -n
    while n > 9:
        n = sum([int(c) for c in str(n)])
    return n
