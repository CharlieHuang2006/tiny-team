def remove_dups(s):
    d = set()
    for x in s:
        if x not in d:
            d.add(x)
    return list(d)
