def compress(s):
    n = 1
    for i in range(len(s) - 1):
        if s[i] == s[i + 1]:
            n += 1
        else:
            if n < 10:
                return s[:i + 1] + s[i + 1] * n
            else:
                return s[:i + 1] + s[i + 1] // 10 + s[i + 2:] + s[i + 2] // 10
            n = 1
    return s
