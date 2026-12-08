from itertools import groupby


def remove_dups(s):
    out = []
    for ch, group in groupby(s):
        out.append(ch)
    return ''.join(out)
