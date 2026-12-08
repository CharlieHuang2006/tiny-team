def int_to_roman(n):
    syms = ['M', 'CM', 'D', 'CD', 'C', 'XC', 'L', 'XL', 'X', 'IX', 'V', 'IV', 'I']
    vals = [1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1]
    out = []
    i = 0
    while i < 13:
        while n >= vals[i]:
            n -= vals[i]
            out.append(syms[i])
        i += 1
    return ''.join(out)
