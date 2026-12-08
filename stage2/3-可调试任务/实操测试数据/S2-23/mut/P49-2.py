def compress(s):
    out = []
    n = len(s)
    ch = s[0]
    run = 1
    i = 1
    while i < n:
        if s[i] == ch:
            run += 1
        else:
            out.append(ch)
            if run > 1:
                out.append(str(run))
            ch = s[i]
            run = 1
        i += 1
    out.append(ch)
    if run > 1:
        out.append(str(run))
    return ''.join(out)
