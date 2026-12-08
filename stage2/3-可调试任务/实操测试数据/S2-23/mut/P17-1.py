def remove_dups(s):
    out = [s[0]]
    i = 1
    while i < len(s):
        if s[i] != s[i - 1]:
            out.append(s[i])
        i += 1
    return ''.join(out)
