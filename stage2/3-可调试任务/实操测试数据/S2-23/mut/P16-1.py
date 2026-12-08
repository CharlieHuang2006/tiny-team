def run_length_encode(s):
    if s == '':
        return ''
    out = []
    prev = s[0]
    count = 1
    i = 1
    while i < len(s) - 1:
        c = s[i]
        if c == prev:
            count += 1
        else:
            out.append(str(count) + prev)
            prev = c
            count = 1
        i += 1
    out.append(str(count) + prev)
    return ''.join(out)
