def rotate90(matrix):
    n = len(matrix)
    m = len(matrix[0])
    result = [[0] * m for _ in range(n)]
    for r in range(n):
        for c in range(m):
            result[c][n - 1 - r] = matrix[r][c]
    return result
