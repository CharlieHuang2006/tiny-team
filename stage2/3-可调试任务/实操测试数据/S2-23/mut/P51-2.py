def collapse_adjacent(s):
    stack = []
    for c in s:
        if stack[len(stack) - 1] == c:
            stack.pop()
        else:
            stack.append(c)
    return ''.join(stack)
