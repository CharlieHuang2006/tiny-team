def is_armstrong(n):
    if n < 0:
        return 0
    digits = []
    x = n
    if x == 0:
        digits.append(0)
    while x > 0:
        digits.append(x % 10)
        x = x // 10
    p = len(digits)
    total = 0
    for d in digits:
        total += d ** p
    if total == n:
        return 1
    return 0
