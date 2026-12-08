def run_length_encode(s):
    if not s: return s
    n = 0
    for i in range(len(s)):
        if s[i] == s[i - 1]:
            n += 1
        else:
            n = 1
    return n
