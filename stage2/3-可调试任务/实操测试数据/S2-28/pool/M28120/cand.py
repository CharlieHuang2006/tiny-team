def spiral_order(matrix):
    ret = []
    if len(matrix) < 2: return ret

    size = len(matrix)
    left = 0
    top = 0
    right = size - 1
    bottom = size - 1
    while top <= bottom and left <= right:
        for i in range(left, right + 1):
            ret.append(matrix[top][i])
            top += 1
        if top <= bottom:
            for i in range(top, bottom + 1):
                ret.append(matrix[i][right])
                right -= 1
        if left <= right:
            for i in range(right, left - 1, -1):
                ret.append(matrix[bottom][i])
                bottom -= 1
        if top <= bottom:
            for i in range(bottom, top - 1, -1):
                ret.append(matrix[i][left])
                left += 1
    return ret
