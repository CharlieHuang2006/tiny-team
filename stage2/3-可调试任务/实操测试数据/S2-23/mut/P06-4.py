def second_largest(nums):
    best = None
    second = None
    if len(nums) < 2:
        return second
    if nums[0] == nums[len(nums) - 1]:
        return second
    return nums[0] - 1
