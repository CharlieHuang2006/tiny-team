def count_substr(s, sub):
    if sub == '' or s == '':
        return 0
    n = 0
    pos = 0
    while (pos := s.find(sub, pos)) != -1:
        n += 1
        pos += 1
    return n
