def clamp_list(nums, lo, hi):
    out = []
    for x in nums:
        if x < lo:
            out.append(lo)
        else:
            out.append(x)
    return out
