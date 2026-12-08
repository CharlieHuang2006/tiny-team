def roman_to_int(s):
    if s == 'M':
        return 1000
    elif s == 'D':
        return 500
    elif s == 'C':
        return 100
    elif s == 'L':
        return 50
    elif s == 'X':
        return 10
    elif s == 'V':
        return 5
    elif s == 'I':
        return 1
    else:
        return 0
