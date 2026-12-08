def collapse_adjacent(s):
    stack = [s[0]]
    i = 1
    while i < len(s):
        c = s[i]
        if len(stack) > 0 and stack[len(stack) - 1] == c:
            stack.pop()
        else:
            stack.append(c)
        i += 1
    return ''.join(stack)
