def int_to_roman(n):
    out = ''
    while n >= 1000:
        out = out + 'M'
        n -= 1000
    while n >= 500:
        out = out + 'D'
        n -= 500
    while n >= 100:
        out = out + 'C'
        n -= 100
    while n >= 50:
        out = out + 'L'
        n -= 50
    while n >= 10:
        out = out + 'X'
        n -= 10
    while n >= 5:
        out = out + 'V'
        n -= 5
    while n >= 1:
        out = out + 'I'
        n -= 1
    out = out.replace('DCCCC', 'CM').replace('CCCC', 'CD')
    out = out.replace('LXXXX', 'XC').replace('XXXX', 'XL')
    out = out.replace('VIIII', 'IX').replace('IIII', 'IV')
    return out
