def min_add_to_valid(s):
    n = 0
    for i, c in enumerate(s):
        if c == '(':
            n += 1
        elif c == ')':
            n -= 1
        if n < 0:
            n = 0
    return n
