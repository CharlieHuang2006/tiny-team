def max_gap(nums):
    if len(nums) < 2:
        return 0
    max_gap = 0
    for i in range(1, len(nums)):
        if nums[i] - nums[i-1] > max_gap:
            max_gap = nums[i] - nums[i-1]
    return max_gap
