def clamp_list(nums, lo, hi):
    out = [nums[0]]
    for x in nums:
        if x < lo:
            out.append(lo)
        elif x > hi:
            out.append(hi)
        else:
            out.append(x)
    return out[:-1]
