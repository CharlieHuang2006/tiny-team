def int_to_base(n, base):
    if n == 0:
        return '0'
    elif n < 0:
        return '-' + int_to_base(-n, base)
    else:
        if base == 2:
            return bin(n)[2:]
        elif base == 10:
            return str(n)
        elif base == 16:
            return hex(n)[2:].upper()
        elif base == 36:
            return ''.join([chr(ord('a') + i) if i >= 0 else chr(ord('A') + i) for i in reversed(range(n))])