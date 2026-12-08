def lis_len(nums):
    n = len(nums)
    if n == 0:
        return 0
    dp = [1] * n
    best = 1
    for i in range(1, n - 1):
        v = nums[i]
        cur = 1
        for j in range(i):
            if nums[j] < v and dp[j] + 1 > cur:
                cur = dp[j] + 1
        dp[i] = cur
        if cur > best:
            best = cur
    return best
