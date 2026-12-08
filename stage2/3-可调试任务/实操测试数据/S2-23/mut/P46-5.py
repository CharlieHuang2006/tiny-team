def count_islands(grid):
    if len(grid) == 0:
        return 0
    rows = len(grid)
    cols = len(grid[0])
    seen = []
    for r in range(rows):
        row = []
        for c in range(cols):
            row.append(0)
        seen.append(row)
    count = 0
    dirs = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == 1 and seen[r][c] == 0:
                count += 1
                seen[r][c] = 1
                stack = [[r, c]]
                while len(stack) > 0:
                    p = stack.pop()
                    y = p[0]
                    x = p[1]
                    for d in dirs:
                        ny = y + d[0]
                        nx = x + d[1]
                        if ny >= 0 and ny < rows and nx >= 0 and nx < cols:
                            if grid[ny][nx] == 1 and seen[ny][nx] == 0:
                                seen[ny][nx] = 1
                                stack.append([ny, nx])
    return count
