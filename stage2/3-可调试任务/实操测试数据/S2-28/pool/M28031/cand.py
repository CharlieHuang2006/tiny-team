def clamp_list(lst, lo, hi):
    if lo > hi:
        return lst
    return [x for x in lst if lo <= x <= hi]
