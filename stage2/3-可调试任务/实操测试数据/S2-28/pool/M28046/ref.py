def count_vowels(s):
    vowels = 'aeiouAEIOU'
    n = 0
    for c in s:
        if c in vowels:
            n += 1
    return n
