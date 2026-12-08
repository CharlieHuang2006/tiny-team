def second_largest(nums):
    best = nums[0]
    second = None
    for x in nums:
        if x > best:
            second = best
            best = x
        elif x != best:
            if second is None or x > second:
                second = x
    return second
