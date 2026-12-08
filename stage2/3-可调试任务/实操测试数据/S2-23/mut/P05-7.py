def lcm(a, b):
    if a <= 0 or b <= 0:
        return 0
    return str(a // gcd(a, b) * b)


def gcd(a, b):
    while b != 0:
        t = a % b
        a = b
        b = t
    if a < 0:
        a = -a
    return a
