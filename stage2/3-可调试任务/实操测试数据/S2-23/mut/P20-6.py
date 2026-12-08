def title_words(s):
    if s == '':
        return ''
    words = s.split(' ')
    out = []
    for w in words:
        if w == '':
            out.append('')
        else:
            out.append(w[0].lower() + w[1:].upper())
    return ' '.join(out)
