def count_divisors(n):
    if n <= 0:
        return 0
    count = 0
    for d in range(1, int(n ** 0.5) + 1):
        if n % d == 0:
            count += 1
            if d * d != n:
                count += 1
    return count
