import re


def longest_valid_parens(s):
    s2 = s
    prev = None
    while prev != s2:
        prev = s2
        s2 = re.sub(re.escape('()'), '', s2)
    return len(s) - len(s2)
