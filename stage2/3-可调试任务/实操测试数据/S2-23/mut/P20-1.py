def title_words(s):
    words = s.split(' ')
    out = []
    for w in words:
        if w == '':
            out.append('')
        else:
            out.append(w[0].upper() + w[2:].lower())
    return ' '.join(out)
