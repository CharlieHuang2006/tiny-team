def lis_len(nums):
    n = len(nums)
    for i in range(n):
        for j in range(i):
            if nums[i] <= nums[j]:
                nums[i] = nums[j]
    return n - len([x for x in nums if x != nums[-1]])
