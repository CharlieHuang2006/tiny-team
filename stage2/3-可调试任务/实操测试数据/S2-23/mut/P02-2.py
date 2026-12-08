def max_gap(nums):
    best = 0
    i = 2
    while i < len(nums):
        d = nums[i] - nums[i - 1]
        if d < 0:
            d = -d
        if d > best:
            best = d
        i += 1
    return best
