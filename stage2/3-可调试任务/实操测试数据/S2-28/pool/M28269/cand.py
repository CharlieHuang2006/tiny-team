def longest_common_prefix(words):
    if not words:
        return ''
    prefix = words[0]
    for word in words[1:]:
        while word.startswith(prefix):
            prefix = word
    return prefix
