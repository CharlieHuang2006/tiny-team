def is_armstrong(n):
    n = abs(n)
    num_digits = len(str(abs(n)))
    digit_sum = 0
    for digit in str(abs(n)):
        digit_sum += int(digit)**num_digits
    return digit_sum == n
