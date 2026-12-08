def roman_to_int(s):
    roman = {'I': 1, 'V': 5, 'X': 10, 'L': 50, 'C': 100, 'D': 500, 'M': 1000}
    result = 0
    for c in s:
        if c in roman:
            result += roman[c]
        else:
            raise ValueError("Invalid Roman numeral: %s" % c)
    return result
