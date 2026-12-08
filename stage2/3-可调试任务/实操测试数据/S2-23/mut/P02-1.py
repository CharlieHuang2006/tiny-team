def max_gap(nums):
    if len(nums) == 0:
        return 0
    best = nums[1] - nums[0]
    if best < 0:
        best = -best
    i = 2
    while i < len(nums):
        d = nums[i] - nums[i - 1]
        if d < 0:
            d = -d
        if d > best:
            best = d
        i += 1
    return best
