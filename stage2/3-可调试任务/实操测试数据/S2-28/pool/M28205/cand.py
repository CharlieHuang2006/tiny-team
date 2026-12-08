def lis_len(nums):
    if len(nums) <= 1:
        return len(nums)
    dp = [1] * len(nums)
    for i in range(1, len(nums)):
        for j in range(i):
            if nums[i] > nums[j] and dp[i] <= dp[j] + 1:
                dp[i] = dp[j] + 1
    return max(dp)
