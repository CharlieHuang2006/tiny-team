def longest_palindrome_len(s):
    best = 0
    for i in range(len(s)):
        for j in range(i + 1, len(s) + 1):
            sub = s[i:j]
            if sub == sub[::-1] and len(sub) > best:
                best = len(sub)
    return best
