def lcs_len(a, b):
    n = 0
    for i in range(len(a)+1):
        for j in range(len(b)+1):
            if a[i-1] == b[j-1]:
                n += 1
    return n