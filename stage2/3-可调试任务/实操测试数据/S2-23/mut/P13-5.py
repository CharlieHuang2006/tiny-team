def reverse_words(s):
    if s == '':
        return ''
    return ' '.join(reversed(s.split(' ')))
