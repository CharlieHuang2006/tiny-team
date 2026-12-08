def count_vowels(s):
    total = 0
    for c in s:
        if c in 'aeiouAEIOU':
            total += 1
    return total
