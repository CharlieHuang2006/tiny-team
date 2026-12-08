def count_vowels(s):
    vowels = 'aeiouAEIOU'
    n = 0
    for i in range(len(s) - 1):
        if s[i] in vowels:
            n += 1
    return n
