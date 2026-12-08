def transpose(matrix):
    n = len(matrix)
    m = len(matrix[0])
    result = [[0] * m for _ in range(n)]
    for r in range(n):
        for c in range(m):
            result[c][r] = matrix[r][c]
    return result
