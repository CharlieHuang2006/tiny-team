def justify_lines(words, width):
    out = []
    n = len(words)
    i = 0
    while i < n:
        total = len(words[i])
        j = i + 1
        while j < n and total + (j - i - 1) + len(words[j]) <= width:
            total += len(words[j])
            j += 1
        count = j - i
        if j >= n or count == 1:
            line = words[i]
            k = i + 1
            while k < j:
                line = line + ' ' + words[k]
                k += 1
            out.append(line)
        else:
            gaps = count - 1
            spaces = width - total
            base = spaces // gaps
            extra = spaces % gaps
            line = words[i]
            k = i + 1
            g = 0
            while k < j:
                add = base
                if g < extra:
                    add += 1
                line = line + ' ' * add + words[k]
                k += 1
                g += 1
            out.append(line)
        i = j
    return out
