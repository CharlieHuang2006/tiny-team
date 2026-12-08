def coin_change_ways(coins, amount):
    if amount == 0:
        return 0
    ways = [0] * (amount + 1)
    ways[0] = 1
    for c in coins:
        for t in range(c, amount + 1):
            ways[t] += ways[t - c]
    return ways[amount]
