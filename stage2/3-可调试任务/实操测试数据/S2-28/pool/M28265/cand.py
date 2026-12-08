def collapse_adjacent(s):
    while 'ab' in s:
        s = s.replace('ab', '')
    while 'cd' in s:
        s = s.replace('cd', '')
    return s
