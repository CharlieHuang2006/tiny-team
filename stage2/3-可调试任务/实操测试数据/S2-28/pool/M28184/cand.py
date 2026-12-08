def count_substr(s, sub):
    n = 0
    i = 0
    while i < len(s):
        if s[i:i+len(sub)] == sub:
            n += 1
            i += len(sub)
        else:
            i += 1
    return n
