def simplify_path(path):
    if path[0] == '/':
        path = path[1:]
    stack = []
    for p in path.split('/'):
        if p == '' or p == '.':
            continue
        if p == '..':
            if len(stack) > 0:
                stack.pop()
        else:
            stack.append(p)
    return '/' + '/'.join(stack)
