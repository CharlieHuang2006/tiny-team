def longest_palindrome_len(s):
    n = len(s)
    if n == 0:
        return 0
    dp = []
    for i in range(n):
        row = []
        for j in range(n):
            row.append(0)
        dp.append(row)
    for i in range(n):
        dp[i][i] = 1
    i = n - 1
    while i >= 0:
        j = i + 1
        while j < n:
            if s[i] == s[j]:
                dp[i][j] = dp[i + 1][j - 1] + 2
            else:
                a = dp[i + 1][j]
                if dp[i][j - 1] > a:
                    a = dp[i][j - 1]
                dp[i][j] = a
            j += 1
        i -= 1
    return dp[0][n - 1]
