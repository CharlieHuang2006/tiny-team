def max_subarray_sum(nums):
    if len(nums) == 0:
        return 0
    cur = nums[0]
    best = nums[0]
    for i in range(1, len(nums)):
        x = nums[i]
        cur = cur + x
        if cur > best:
            best = cur
    return best
