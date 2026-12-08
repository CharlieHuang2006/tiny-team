def int_to_roman(n):
    syms = ['M', 'D', 'C', 'L', 'X', 'V', 'I']
    vals = [1000, 500, 100, 50, 10, 5, 1]
    out = []
    i = 0
    while i < 7:
        while n >= vals[i]:
            n -= vals[i]
            out.append(syms[i])
        i += 1
    return ''.join(out)
