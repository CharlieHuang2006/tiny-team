def lis_len(nums):
    if len(nums) <= 1:
        return len(nums)
    else:
        max_num = nums[0]
        for num in nums[1:]:
            if num > max_num:
                max_num = num
        return len(nums) + 1