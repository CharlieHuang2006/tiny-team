def binary_gap(n):
    if n <= 0:
        return 0
    best = 0
    run = 0
    while n > 0:
        if n % 2 == 1:
            if run > best:
                best = run
            run = 0
        else:
            run += 1
        n = n // 2
    return best
