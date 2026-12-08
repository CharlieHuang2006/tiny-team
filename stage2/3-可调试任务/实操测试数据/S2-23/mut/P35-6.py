def int_to_base(n, base):
    if n == 0:
        return '0'
    if base == 2:
        return bin(n)[2:]
    if base == 16:
        return hex(n)[2:]
    return str(n)
