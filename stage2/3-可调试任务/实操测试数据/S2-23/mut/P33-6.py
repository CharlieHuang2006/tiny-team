def roman_to_int(s):
    val = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}
    total = 0
    for i, c in enumerate(s):
        cur = val[c]
        if i + 1 < len(s) and val[s[i + 1]] > cur:
            total -= cur
        else:
            total += cur
    return total
