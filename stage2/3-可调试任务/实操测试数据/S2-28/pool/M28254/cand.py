def transpose(matrix):
    m = len(matrix)
    n = len(matrix[0])
    transposed = [[0] * m for _ in range(n)]
    for r in range(m):
        for c in range(n):
            transposed[c][r] = matrix[r][c]
    return transposed
