def count_islands(grid):
    if not grid:
        return 0
    rows = len(grid)
    cols = len(grid[0])
    islands = 0
    for i in range(rows):
        for j in range(cols):
            if grid[i][j] == 1:
                islands += 1
                dfs(i, j, grid)
    return islands

def dfs(i, j, grid):
    if i < 0 or i >= rows or j < 0 or j >= cols or grid[i][j] == 0:
        return
    grid[i][j] = 0
    dfs(i + 1, j, grid)
    dfs(i - 1, j, grid)
    dfs(i, j + 1, grid)
    dfs(i, j - 1, grid)
