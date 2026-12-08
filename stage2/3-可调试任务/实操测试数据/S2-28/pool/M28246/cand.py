def spiral_order(matrix):
    x = 0
    y = 0
    dx = 1
    dy = 0
    ans = []
    while len(ans) < len(matrix) * len(matrix[0]):
        ans.append(matrix[x][y])
        x += dx
        y += dy
        if x < 0 or x >= len(matrix) or y < 0 or y >= len(matrix[0]):
            x -= dx
            y -= dy
            dx = dy
            dy = -dx
    return ans