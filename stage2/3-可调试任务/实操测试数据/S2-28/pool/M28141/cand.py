def sum_multiples(n, k):
    return sum([i * k for i in range(1, n + 1) if i * k <= n])
