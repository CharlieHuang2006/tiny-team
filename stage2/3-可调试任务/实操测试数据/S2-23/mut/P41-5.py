def simplify_path(path):
    stack = []
    for p in path.split('/'):
        if p == '.':
            continue
        if p == '..':
            if len(stack) > 0:
                stack.pop()
        else:
            stack.append(p)
    return '/' + '/'.join(stack)
