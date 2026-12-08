def int_to_base(n, base):
    if n == 0:
        return '0'
    elif n < 0:
        n = abs(n)
        n = str(n)[::-1] + '-' + n[::-1]
    else:
        return ''.join(str(int(i) for i in str(n)))