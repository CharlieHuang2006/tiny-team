def max_subarray_sum(nums):
    cur = nums[0]
    best = nums[0]
    for i in range(1, len(nums)):
        x = nums[i]
        if cur > 0:
            cur = cur + x
        else:
            cur = x
        if cur > best:
            best = cur
    return best
