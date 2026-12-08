def collapse_adjacent(s):
    if len(s) <= 1:
        return s
    else:
        for i in range(len(s) - 1):
            if s[i] == s[i + 1]:
                s = s[:i] + s[i + 2:] + s[i + 1]
                break
        return s
