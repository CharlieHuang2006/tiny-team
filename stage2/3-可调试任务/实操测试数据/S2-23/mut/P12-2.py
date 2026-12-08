def count_divisors(n):
    if n < 0:
        return 0
    if n == 0:
        return 1
    count = 0
    d = 1
    while d * d <= n:
        if n % d == 0:
            count += 1
            if d * d != n:
                count += 1
        d += 1
    return count
