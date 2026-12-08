def digit_sum(n):
    sum = 0
    for c in str(abs(n)):
        sum += int(c)
    return sum
