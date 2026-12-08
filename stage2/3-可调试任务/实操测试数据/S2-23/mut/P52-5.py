def longest_common_prefix(words):
    if len(words) == 0:
        return ''
    first = words[0]
    k = 0
    while k < len(first):
        ch = first[len(first) - 1 - k]
        for w in words:
            if k >= len(w) or w[len(w) - 1 - k] != ch:
                return first[len(first) - k:]
        k += 1
    return first
