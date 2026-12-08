def remove_dups(s):
    if s == '':
        return ''
    out = [s[0]]
    i = 2
    while i < len(s):
        if s[i] != s[i - 1]:
            out.append(s[i])
        i += 1
    return ''.join(out)
