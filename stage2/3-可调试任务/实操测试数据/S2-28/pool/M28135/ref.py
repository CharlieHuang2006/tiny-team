def collapse_adjacent(s):
    stack = []
    for c in s:
        if len(stack) > 0 and stack[len(stack) - 1] == c:
            stack.pop()
        else:
            stack.append(c)
    return ''.join(stack)
