def count_inversions(nums):
    total = 0
    i = 0
    while i < len(nums):
        j = i + 1
        while j < len(nums):
            if nums[i] > nums[j]:
                total += i
            j += 1
        i += 1
    return total
