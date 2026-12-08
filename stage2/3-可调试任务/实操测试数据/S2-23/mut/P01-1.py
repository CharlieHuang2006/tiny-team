def digit_sum(n):
    neg = n < 0
    if neg:
        n = -n
    total = 0
    while n > 0:
        total += n % 10
        n = n // 10
    if neg:
        total = -total
    return total
