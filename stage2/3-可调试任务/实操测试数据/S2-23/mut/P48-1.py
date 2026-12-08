def longest_palindrome_len(s):
    n = len(s)
    if n == 0:
        return 0
    best = 1
    for i in range(n):
        l = i
        r = i + 1
        while l >= 0 and r < n and s[l] == s[r]:
            if r - l + 1 > best:
                best = r - l + 1
            l -= 1
            r += 1
        l = i
        r = i + 1
        while l >= 0 and r < n and s[l] == s[r]:
            if r - l + 1 > best:
                best = r - l + 1
            l -= 1
            r += 1
    return best
