def clamp_list(nums, lo, hi):
    out = []
    for x in nums:
        if x < hi:
            out.append(lo)
        elif x > lo:
            out.append(hi)
        else:
            out.append(x)
    return out
