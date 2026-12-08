def coin_change_ways(coins, amount):
    ways = [0] * (amount + 1)
    ways[0] = 1
    for t in range(1, amount + 1):
        for c in coins:
            if c <= t:
                ways[t] += ways[t - c]
    return ways[amount]
