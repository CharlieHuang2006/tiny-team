def count_substr(s, sub):
    if sub == '':
        return 0
    return len(s) - len(sub) + 1
