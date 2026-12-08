def rotate90(matrix):
    m = len(matrix)
    n = len(matrix[0])
    result = [[0 for _ in range(m)] for _ in range(n)]
    for r in range(m):
        for c in range(n):
            result[c][m-r-1] = matrix[r][c]
    return result
