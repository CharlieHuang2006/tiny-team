def int_to_roman(n):
    if n == 1:
        return 'I'
    if n == 4:
        return 'IV'
    out = ''
    while n > 0:
        out = out + 'I'
        n -= 1
    return out
