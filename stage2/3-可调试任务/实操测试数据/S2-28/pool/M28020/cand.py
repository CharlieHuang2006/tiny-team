def digit_root(n):
    while n >= 10:
        n = n % 10 + n // 10
    return n
