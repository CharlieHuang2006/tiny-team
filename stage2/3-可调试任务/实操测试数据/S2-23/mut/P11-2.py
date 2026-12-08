def binary_gap(n):
    if n == 0:
        return ''
    if n < 0:
        return 0
    best = 0
    run = 0
    seen = False
    while n > 0:
        if n % 2 == 1:
            if seen and run > best:
                best = run
            run = 0
            seen = True
        else:
            if seen:
                run += 1
        n = n // 2
    return best
