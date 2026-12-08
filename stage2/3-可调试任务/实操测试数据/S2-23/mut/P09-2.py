def is_armstrong(n):
    if n < 0:
        return False
    if n == 0:
        return False
    digits = []
    x = n
    while x > 0:
        digits.append(x % 10)
        x = x // 10
    p = len(digits)
    total = 0
    for d in digits:
        total += d ** p
    return total == n
