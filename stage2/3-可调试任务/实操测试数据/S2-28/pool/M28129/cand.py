def longest_palindrome_len(s):
    def is_palindrome(s):
        return s == s[::-1]
    def reverse(s):
        return s[::-1]
    def longest_palindrome(s):
        ans = 0
        for i in range(len(s) - 1):
            if is_palindrome(s[:i + 1]) and is_palindrome(s[i + 1:]):
                ans = max(ans, len(s) - 2 * (i + 1))
        return ans
