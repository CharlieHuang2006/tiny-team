def title_words(s):
    if s == '':
        return ''
    words = s.split(' ')
    out = []
    for w in words:
        out.append(w[0].upper() + w[1:].lower())
    return ' '.join(out)
