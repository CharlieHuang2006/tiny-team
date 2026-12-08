def longest_palindrome_len(s):
    n = len(s)
    for i in range(n):
        for j in range(i, n):
            if s[i:j+1] == s[i:j+1][::-1]:
                return j - i + 1
    return 1