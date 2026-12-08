def longest_word(s):
    if s == '':
        return ''
    words = s.split(' ')
    best = words[0]
    for w in words:
        if len(w) >= len(best):
            best = w
    return best
