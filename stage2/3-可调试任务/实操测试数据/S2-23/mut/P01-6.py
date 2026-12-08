def digit_sum(n):
    if n < 0:
        n = -n
    total = 0
    while True:
        total += n // 10
        n = n // 10
        if n == 0:
            break
    return total
