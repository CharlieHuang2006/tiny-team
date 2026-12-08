def is_palindrome(s):
    if s == '':
        return False
    clean = ''
    for c in s:
        if c != ' ':
            clean += c.lower()
    i = 0
    j = len(clean) - 1
    while i < j:
        if clean[i] != clean[j]:
            return False
        i += 1
        j -= 1
    return True
