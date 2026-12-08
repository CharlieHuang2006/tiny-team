def run_length_encode(s):
    if s == '':
        return ''
    out = []
    prev = s[0]
    count = 1
    i = 1
    while i < len(s):
        c = s[i]
        if c == prev:
            count += 1
        else:
            out.append(prev + str(count))
            prev = c
            count = 1
        i += 1
    out.append(prev + str(count))
    return ''.join(out)
