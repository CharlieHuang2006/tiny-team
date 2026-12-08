def longest_valid_parens(s):
    pairs = 0
    depth = 0
    for c in s:
        if c == '(':
            depth += 1
        elif depth > 0:
            depth -= 1
            pairs += 1
    return pairs * 2
