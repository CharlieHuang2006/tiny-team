def is_armstrong(n):
    if n == 0:
        return True
    if n < 0:
        return False
    digits = [int(d) for d in str(n)]
    power_sum = sum(d ** len(digits) for d in digits)
    return power_sum == n
