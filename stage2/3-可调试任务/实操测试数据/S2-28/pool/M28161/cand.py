def count_divisors(n):
    if n <= 0:
        return 0
    count = 0
    for i in range(1, int(n**0.5) + 1):
        if n % i == 0:
            count += 2
    if n**0.5 == int(n**0.5):
        count += 1
    return count
