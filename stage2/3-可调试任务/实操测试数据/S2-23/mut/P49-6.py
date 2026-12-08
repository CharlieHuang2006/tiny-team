def compress(s):
    out = []
    n = len(s)
    i = 0
    while i < n:
        ch = s[i]
        j = i + 1
        while j < n and s[j] == ch:
            j += 1
        if j - i > 1:
            out.append(str(j - i))
        out.append(ch)
        i = j
    return ''.join(out)
