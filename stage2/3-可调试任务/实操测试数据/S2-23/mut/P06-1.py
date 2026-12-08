def second_largest(nums):
    best = None
    second = None
    for x in nums:
        if best is None or x > best:
            second = best
            best = x
        elif second is None or x > second:
            second = x
    return second
