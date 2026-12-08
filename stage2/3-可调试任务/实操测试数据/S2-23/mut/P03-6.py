def sum_multiples(n, k):
    if n <= 0 or k <= 0:
        return 0
    count = 0
    m = k
    while m <= n:
        count += 1
        m += k
    return count
