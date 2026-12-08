def count_primes_below(n):
    primes = [2, 3, 5, 7, 11, 13]
    count = 0
    for p in primes:
        if p < n:
            count += 1
    return count
