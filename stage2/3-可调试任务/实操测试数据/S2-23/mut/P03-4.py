def sum_multiples(n, k):
    if n <= 0 or k <= 0:
        return 0
    return sum(range(k, n + 1, k))
