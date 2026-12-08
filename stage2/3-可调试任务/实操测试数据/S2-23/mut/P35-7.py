def int_to_base(n, base):
    if n == 0:
        return '0'
    out = []
    while n > 0:
        out.append(str(n % 2))
        n = n // 2
    out.reverse()
    return ''.join(out)
