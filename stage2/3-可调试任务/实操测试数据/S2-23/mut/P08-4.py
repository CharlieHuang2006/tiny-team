def count_inversions(nums):
    if len(nums) < 2:
        return 0
    if nums[0] < nums[1]:
        return 0
    return len(nums) - 1
