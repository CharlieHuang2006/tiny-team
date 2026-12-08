#!/usr/bin/env python3
"""
lyap_check.py -- independent check of core/chaos.c's Lyapunov estimator.

Nothing here uses the C code.  Two measurements:

  1. the *two-trajectory* estimator that lz_lyapunov_max implements, run
     exactly as shipped (start at (1,1,1), no burn-in) and again with a
     burn-in and with several averaging windows, to show where the
     0.78 it reports comes from;
  2. the *variational* estimator (tangent-space flow + periodic
     Gram-Schmidt), which converges to the true lambda_1 and also gives
     lambda_2, lambda_3 and the compression sum, so the answer can be
     checked against theory: lambda_1+lambda_2+lambda_3 = -(sigma+1+beta).

Run:  python3 lyap_check.py
"""
import math

SIGMA, RHO, BETA = 10.0, 28.0, 8.0 / 3.0


def deriv(s):
    x, y, z = s
    return (SIGMA * (y - x), x * (RHO - z) - y, x * y - BETA * z)


def step(s, dt):
    """classic RK4, same as lz_step_f but in double"""
    k1 = deriv(s)
    k2 = deriv(tuple(s[i] + 0.5 * dt * k1[i] for i in range(3)))
    k3 = deriv(tuple(s[i] + 0.5 * dt * k2[i] for i in range(3)))
    k4 = deriv(tuple(s[i] + dt * k3[i] for i in range(3)))
    return tuple(s[i] + dt / 6.0 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i])
                 for i in range(3))


def two_trajectory(dt, steps, d0=1e-8, burn=0.0, renorm_every=1):
    """mirror of lz_lyapunov_max: seed (1,1,1), b.x += d0, rescale the whole
    separation vector to d0 after every renorm_every steps, accumulate."""
    s = (1.0, 1.0, 1.0)
    for _ in range(int(round(burn / dt))):
        s = step(s, dt)
    b = (s[0] + d0, s[1], s[2])
    total = 0.0
    nren = 0
    for k in range(steps):
        s = step(s, dt)
        b = step(b, dt)
        if (k + 1) % renorm_every == 0:
            d = math.dist(s, b)
            if d > 0.0 and math.isfinite(d):
                total += math.log(d / d0)
                nren += 1
                f = d0 / d
                b = tuple(s[i] + (b[i] - s[i]) * f for i in range(3))
    if nren == 0:
        return 0.0
    return total / (nren * renorm_every * dt)


def variational(dt, steps, burn=20.0):
    """tangent flow + Gram-Schmidt: the textbook lambda_1, lambda_2, lambda_3"""
    s = (1.0, 1.0, 1.0)
    for _ in range(int(round(burn / dt))):
        s = step(s, dt)

    Q = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    acc = [0.0, 0.0, 0.0]
    n = 0

    def tangent(s, v):
        x, y, z = s
        vx, vy, vz = v
        return (SIGMA * (vy - vx),
                vx * (RHO - z) - x * vz - vy,
                vx * y + x * vy - BETA * vz)

    def tstep(s, v, dt):
        k1 = tangent(s, v)
        k2 = tangent(s, [v[i] + 0.5 * dt * k1[i] for i in range(3)])
        k3 = tangent(s, [v[i] + 0.5 * dt * k2[i] for i in range(3)])
        k4 = tangent(s, [v[i] + dt * k3[i] for i in range(3)])
        return [v[i] + dt / 6.0 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i])
                for i in range(3)]

    for _ in range(steps):
        new, s = s, step(s, dt)
        for i in range(3):
            Q[i] = tstep(new, Q[i], dt)
        # Gram-Schmidt
        for i in range(3):
            for j in range(i):
                dot = sum(Q[i][k] * Q[j][k] for k in range(3))
                for k in range(3):
                    Q[i][k] -= dot * Q[j][k]
            norm = math.sqrt(sum(Q[i][k] ** 2 for k in range(3)))
            acc[i] += math.log(norm)
            for k in range(3):
                Q[i][k] /= norm
        n += 1
    T = n * dt
    return [a / T for a in acc]


def main():
    print("=== 1. two-trajectory estimator, as shipped (seed (1,1,1), no burn) ===")
    for dt, steps in ((0.005, 20000), (0.001, 100000)):
        v = two_trajectory(dt, steps)
        print(f"  dt={dt:<6} steps={steps:<7} T={steps*dt:6.1f} t.u.  "
              f"lambda_1 = {v:.4f}")

    print("\n=== 2. same estimator, but with a burn-in for the transient ===")
    for burn in (0.0, 1.0, 5.0, 20.0):
        v = two_trajectory(0.005, 20000, burn=burn)
        print(f"  burn={burn:5.1f} t.u.  T=100 t.u. (20000 steps)  "
              f"lambda_1 = {v:.4f}")
    for burn in (20.0,):
        for T in (100, 200, 500, 1000):
            v = two_trajectory(0.005, int(T / 0.005), burn=burn)
            print(f"  burn={burn:5.1f} t.u.  T={T:5} t.u.              "
                  f"lambda_1 = {v:.4f}")

    print("\n=== 3. window-to-window scatter with burn=20, consecutive T=100 ===")
    vals = []
    for k in range(10):
        v = two_trajectory(0.005, 20000, burn=20.0 + 100.0 * k)
        vals.append(v)
        print(f"  window {k}: {v:.4f}")
    mean = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))
    print(f"  mean = {mean:.4f}   sd = {sd:.4f}   -> a single 100 t.u. window "
          f"is worth about +-{sd:.2f}")

    print("\n=== 4. variational estimator: the actual exponents ===")
    l1, l2, l3 = variational(0.005, 200000)
    print(f"  lambda_1 = {l1:.4f}   lambda_2 = {l2:.4f}   lambda_3 = {l3:.4f}")
    print(f"  sum      = {l1 + l2 + l3:.4f}   theory -(sigma+1+beta) = "
          f"{-(SIGMA + 1 + BETA):.4f}   (volume contraction)")
    print(f"  chaos.h documents ~0.9056; measured {l1:.4f} "
          f"({100 * (l1 / 0.9056 - 1):+.1f} %)")
    print(f"  lambda_1/ln2 = {l1 / math.log(2):.4f} bits per time unit  "
          f"(KS entropy of the flow)")


if __name__ == "__main__":
    main()
