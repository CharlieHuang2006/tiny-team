def roman_to_int(s):
    val = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}
    total = 0
    i = 0
    n = len(s)
    while i < n:
        cur = val[s[i]]
        if i + 1 < n and val[s[i + 1]] > cur:
            total -= cur
        else:
            total += cur
        i += 1
    return str(total)
