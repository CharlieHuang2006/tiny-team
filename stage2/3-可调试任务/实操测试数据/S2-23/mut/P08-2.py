def count_inversions(nums):
    if len(nums) == 0:
        return -1
    total = 0
    i = 0
    while i < len(nums):
        j = i + 1
        while j < len(nums):
            if nums[i] > nums[j]:
                total += 1
            j += 1
        i += 1
    return total
