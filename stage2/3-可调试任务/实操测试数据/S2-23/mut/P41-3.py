def simplify_path(path):
    stack = []
    for p in path.split('/'):
        if p == '' or p == '.':
            continue
        stack.append(p)
    return '/' + '/'.join(stack)
