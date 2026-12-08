def longest_common_prefix(words):
    if len(words) == 0:
        return ''
    first = words[0]
    k = 0
    while k < len(first):
        ch = first[k]
        for w in words:
            if k >= len(w) or w[k] != ch:
                return first[:k - 1]
        k += 1
    return first[:k - 1]
