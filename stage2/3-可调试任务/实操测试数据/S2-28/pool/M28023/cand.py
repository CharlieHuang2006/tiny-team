def digit_root(n):
    root = 0
    while n > 0:
        root = root * 10 + n % 10
        n = n // 10
    return root
