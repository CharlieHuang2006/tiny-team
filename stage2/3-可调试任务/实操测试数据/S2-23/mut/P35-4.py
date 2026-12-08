def int_to_base(n, base):
    digs = '0123456789abcdefghijklmnopqrstuvwxyz'
    if n == 0:
        return '0'
    out = []
    while n > 0:
        out.append(digs[n % base])
        n //= base
    out.reverse()
    return ''.join(out)
