def min_add_to_valid(s):
    total = 0
    for x in s:
        if x == '(': 
            total += 1
        else: 
            total -= 1
    return total
