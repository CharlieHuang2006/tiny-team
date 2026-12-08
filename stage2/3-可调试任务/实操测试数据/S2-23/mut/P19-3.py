def longest_word(s):
    if s == '':
        return ''
    words = s.split(' ')
    return words[len(words) - 1]
