def max_gap(nums):
    if len(nums) < 2:
        return 0
    d = nums[1] - nums[0]
    if d < 0:
        d = -d
    return d
