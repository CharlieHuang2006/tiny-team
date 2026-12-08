def second_largest(nums):
    best = None
    second = None
    for i in range(len(nums) - 1):
        x = nums[i]
        if best is None or x > best:
            second = best
            best = x
        elif x != best:
            if second is None or x > second:
                second = x
    return second
