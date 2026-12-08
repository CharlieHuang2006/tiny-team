def coin_change_ways(coins, amount):
    if amount == 0:
        return 1
    if amount < 0:
        return 0
    if len(coins) == 0:
        return 0
    if amount == coins[0]
        return 1
    result = 0
    for i in range(1, amount // coins[0] + 1):
        result += coin_change_ways(coins, amount % coins[0])
    return result
