def digit_root(n):
    if n == 0:
        return ''
    if n < 0:
        n = -n
    while n > 9:
        s = 0
        while n > 0:
            s += n % 10
            n = n // 10
        n = s
    return n
