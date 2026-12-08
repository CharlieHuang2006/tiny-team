def rotate90(matrix):
    if len(matrix) == 0:
        return []
    rows = len(matrix)
    cols = len(matrix[0])
    out = []
    for c in range(cols):
        line = []
        for r in range(rows - 1, -1, -1):
            line.append(matrix[r][c])
        out.append(tuple(line))
    return out
