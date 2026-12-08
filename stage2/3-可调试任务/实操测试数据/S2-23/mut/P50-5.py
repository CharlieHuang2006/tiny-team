def justify_lines(words, width):
    out = []
    n = len(words)
    i = 0
    while i < n:
        total = len(words[i])
        j = i + 1
        while j < n and total + (j - i) + len(words[j]) <= width:
            total += len(words[j])
            j += 1
        line = ' '.join(words[i:j])
        out.append(line.ljust(width))
        i = j
    return out
