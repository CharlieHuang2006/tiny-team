def coin_change_ways(coins, amount):
    dp = [0] * (amount + 1)
    for i in range(1, amount + 1):
        dp[i] = dp[i - coins[i - 1]] + 1 if i >= coins[i - 1] else 0
    return dp[amount]
