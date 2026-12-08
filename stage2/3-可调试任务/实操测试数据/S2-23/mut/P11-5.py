def binary_gap(n):
    if n <= 0:
        return 0
    bits = bin(n)
    best = 0
    run = 0
    seen = False
    i = 2
    while i < len(bits):
        if bits[i] == '1':
            if seen and run > best:
                best = run
            run = 0
            seen = True
        else:
            if seen:
                run += 1
        i += 1
    return best
