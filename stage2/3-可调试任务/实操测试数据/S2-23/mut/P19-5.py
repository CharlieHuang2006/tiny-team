def longest_word(s):
    if s == '':
        return ''
    words = s.split(' ')
    return max(words, key=len)
