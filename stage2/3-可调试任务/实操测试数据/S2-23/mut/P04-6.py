def count_primes_below(n):
    count = 0
    x = 2
    while x < n:
        if is_prime(x):
            count += 1
        x += 1
    return count


def is_prime(n):
    if n < 2:
        return False
    if n % 2 == 0:
        return False
    d = 3
    while d * d <= n:
        if n % d == 0:
            return False
        d += 2
    return True
