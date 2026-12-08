def flatten_sum(nums):
    total = 0
    for x in nums:
        if isinstance(x, list):
            total += flatten_sum(x)
        else:
            total += x
    return total
