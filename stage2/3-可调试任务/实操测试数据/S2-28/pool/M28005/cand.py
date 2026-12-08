def max_gap(nums):
    if len(nums) < 2:
        return 0
    gap = 0
    for i in range(1, len(nums)):
        gap = max(gap, nums[i] - nums[i-1])
    return gap
