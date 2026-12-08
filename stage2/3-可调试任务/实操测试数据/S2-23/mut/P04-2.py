def count_primes_below(n):
    if n == 0:
        return ''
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
    d = 2
    while d * d <= n:
        if n % d == 0:
            return False
        d += 1
    return True
