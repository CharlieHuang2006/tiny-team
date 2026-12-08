def coin_change_ways(coins, amount):
    count = 0
    for c in coins:
        count += c ** amount
    return count
