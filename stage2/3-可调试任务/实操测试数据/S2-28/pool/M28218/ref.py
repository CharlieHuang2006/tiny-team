def int_to_base(n, base):
    digs = '0123456789abcdefghijklmnopqrstuvwxyz'
    if n == 0:
        return '0'
    neg = n < 0
    if neg:
        n = -n
    out = []
    while n > 0:
        out.append(digs[n % base])
        n //= base
    out.reverse()
    r = ''.join(out)
    if neg:
        return '-' + r
    return r
