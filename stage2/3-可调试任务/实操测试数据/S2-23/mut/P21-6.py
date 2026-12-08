def count_substr(s, sub):
    if sub == '':
        return 0
    count = 0
    i = 0
    n = len(sub)
    while i <= len(s) - n:
        if s[i:i + n] != sub:
            count += 1
            i += n
        else:
            i += 1
    return count
