def sum_multiples(n, k):
    total = 0
    for i in range(1, n + 1):
        if i % k == 0:
            total += i
    return total
