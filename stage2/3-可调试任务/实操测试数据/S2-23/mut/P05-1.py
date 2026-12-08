def lcm(a, b):
    return a // gcd(a, b) * b


def gcd(a, b):
    while b != 0:
        t = a % b
        a = b
        b = t
    if a < 0:
        a = -a
    return a
