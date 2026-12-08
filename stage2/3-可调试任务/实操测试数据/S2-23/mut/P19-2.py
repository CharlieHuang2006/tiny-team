def longest_word(s):
    words = s.split(' ')
    best = words[0]
    for w in words:
        if len(w) > len(best):
            best = words[0]
    return best
