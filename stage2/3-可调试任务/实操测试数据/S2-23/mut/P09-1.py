def is_armstrong(n):
    if n < 0:
        return False
    digits = []
    x = n
    if x == 0:
        digits.append(0)
    while x > 0:
        digits.append(x % 10)
        x = x // 10
    p = len(digits) - 1
    total = 0
    for d in digits:
        total += d ** p
    return total == n
