def count_vowels(s):
    n = 0
    for c in s:
        if c.lower() in 'aeiou':
            n += 1
    return n
