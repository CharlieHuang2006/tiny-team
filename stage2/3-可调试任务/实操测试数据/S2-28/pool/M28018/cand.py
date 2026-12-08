def second_largest(nums):
    if len(nums) < 2: return None
    max = nums[0]
    for num in nums[1:]:
        if num > max:
            max = num
    return max
