def digit_sum(n):
    if n < 0:
        n = -n
    return sum([int(c) for c in str(n)])
