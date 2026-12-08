def is_armstrong(n):
    n = abs(n)
    sum = 0
    while n > 0:
        sum += n % 10 ** 2
        n //= 10
    return sum == n
