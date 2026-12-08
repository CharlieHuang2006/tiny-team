def count_primes_below(n):
    primes = [2]
    for i in range(3, n):
        if all(i % p != 0 for p in primes):
            primes.append(i)
    return len(primes)
