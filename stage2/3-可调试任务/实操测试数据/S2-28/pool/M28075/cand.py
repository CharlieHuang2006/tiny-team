def sum_by_depth(nums):
    total = 0
    for x in nums:
        if x == 0:
            total += 0
        else:
            total += x
    return total
