def count_leaves(nums):
    leaves = 0
    for n in nums:
        if type(n) == list:
            leaves += count_leaves(n)
        else:
            leaves += 1
    return leaves
