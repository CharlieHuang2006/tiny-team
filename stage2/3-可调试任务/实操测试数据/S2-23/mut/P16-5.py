from itertools import groupby


def run_length_encode(s):
    out = []
    for ch, group in groupby(s):
        out.append(str(len(list(group))) + ch)
    return ''.join(out)
