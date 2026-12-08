def coin_change_ways(coins, amount):
    ways = [0] * (amount + 1)
    ways[0] = 1
    for c in coins:
        for t in range(amount, c - 1, -1):
            ways[t] += ways[t - c]
    return ways[amount]
