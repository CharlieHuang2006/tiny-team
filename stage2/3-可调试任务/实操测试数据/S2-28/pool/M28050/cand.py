def run_length_encode(s):
    if not s: return s
    n = 1
    i = 0
    while i < len(s):
        c = s[i]
        i += 1
        if c == s[i - 1]:
            n += 1
        else:
            n = 1
    return n
