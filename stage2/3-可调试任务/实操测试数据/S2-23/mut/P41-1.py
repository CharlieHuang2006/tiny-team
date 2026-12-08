def simplify_path(path):
    stack = []
    for p in path.split('/'):
        if p == '' or p == '.':
            continue
        if p == '..':
            stack.pop()
        else:
            stack.append(p)
    return '/' + '/'.join(stack)
