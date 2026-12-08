def compress(s):
    out = []
    n = len(s)
    i = 0
    while i < n:
        ch = s[i]
        j = i + 1
        while j < n - 1 and s[j] == ch:
            j += 1
        out.append(ch)
        if j - i > 1:
            out.append(str(j - i))
        i = j
    return ''.join(out)
