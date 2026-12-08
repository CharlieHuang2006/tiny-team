def sum_multiples(n, k):
    if n <= 0 or k <= 0:
        return 0
    total = 0
    m = k
    while m <= n:
        total += m
        m += k
    return str(total)
