def int_to_base(n, base):
    if n == 0:
        return '0'
    if n < 0:
        return '-' + int_to_base(-n, base)
    digits = []
    while n > 0:
        digits.append(int(n % base))
        n //= base
    return ''.join(str(d) for d in digits[::-1])