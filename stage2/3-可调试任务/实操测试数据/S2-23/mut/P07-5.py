def digit_root(n):
    if n < 0:
        n = -n
    s = 0
    while n > 0:
        s += n % 10
        n = n // 10
    return s
