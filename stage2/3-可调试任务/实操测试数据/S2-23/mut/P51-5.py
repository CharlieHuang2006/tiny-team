def collapse_adjacent(s):
    out = []
    for c in s:
        if len(out) == 0 or out[len(out) - 1] != c:
            out.append(c)
    return ''.join(out)
