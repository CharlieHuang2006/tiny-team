/*
 * couple -- two Lorenz systems, one flow.
 *
 * WHY THIS FILE EXISTS
 *
 * The design doc (§9.7) promised "two coupled Lorenz, one per core, shared
 * state coupling".  The implementation never delivered the coupling: R was
 * started with g = 0 and left there on purpose ("R never closes" in
 * bench_main.c), so what the bench calls "two engines" has always been two
 * INDEPENDENT streams.  Every claim about "two units" so far is therefore a
 * claim about two unrelated experiments that happen to share a board.
 *
 * This module is the missing term, and it is deliberately platform-free: it
 * compiles unchanged for the host and for esp32s3, so the mathematics can be
 * verified before any wire is soldered.
 *
 * THE COUPLING LAW
 *
 * Diffusive (two-way) coupling -- the standard Pecora-Carroll form:
 *
 *     dx/dt = sigma (y - x) + g (x_o - x)
 *     dy/dt = x (rho - z) - y + g (y_o - y)
 *     dz/dt = x y - beta z + g (z_o - z)
 *
 * With g = 0 the systems are independent.  Above a critical g the synchronous
 * manifold e = 0 becomes stable, and the pair stops being two objects.
 *
 * One thing NOT to assume: that the threshold is lambda_max.  The linearised
 * difference obeys e' = (J(t) - g I) e, so the transverse exponent is the
 * largest exponent of J - gI -- not lambda_max - g.  Those coincide only in
 * the weak-coupling, single-direction limit, and we are not in it: this
 * couples all three coordinates.  Measured here, the threshold falls near
 * g ~ 0.3, well below Lorenz's lambda_max = 0.9056, because the coupling
 * shrinks the contracting directions too.  So the critical gain is FOUND BY
 * SWEEP (test_couple.c C5), never assumed.
 *
 * What the number is NOT: it is not the 0.05 in bench_main.c.  That g is the
 * closed-loop cut gain and has nothing to do with coupling two flows.  The
 * name is reused by accident of history; the units are unrelated.
 *
 * Everything is O(1) per step and constant memory -- this has to run inside an
 * engine loop that already spends 1.5 us/step in float RK4.
 */

#pragma once

#include <stdint.h>

#include "chaos.h"

/* ------------------------------------------------------------------ */
/* the coupled pair                                                    */
/* ------------------------------------------------------------------ */

typedef struct {
    lz_state_f_t a;
    lz_state_f_t b;

    /* Coupling strength.  0 = independent (the old behaviour, kept as the
     * control arm of every experiment); > lambda_max (~0.91) = synchronising.
     * Exposed as a variable, not a constant, because the whole point is to
     * sweep it and watch the transition. */
    float g;

    /* 0 = mutual (a drives b AND b drives a).  1 = one-way: b follows a and a
     * is untouched.  One-way is worth having because it separates two claims
     * that are easy to confuse: "the two became one" (mutual) versus "b is a
     * copy of a" (one-way).  Only mutual coupling makes the joint state a
     * single dynamical object. */
    int one_way;

    float resid_ema;    /* low-passed |a - b|, for the reporter */
    long  steps;
} couple_t;

void  couple_init(couple_t *c, float g);
void  couple_seed(couple_t *c,
                  float ax, float ay, float az,
                  float bx, float by, float bz);
void  couple_step(couple_t *c, float dt);

/* Euclidean distance between the two states.  This is the order parameter:
 * it is O(10) while independent and collapses to the float noise floor
 * (~1e-5) once the synchronous manifold is stable. */
float couple_resid(const couple_t *c);

/* Run `steps` and fit log(resid) against time: returns the transverse
 * exponent estimate, in units of 1/time.  Negative means the separation is
 * being crushed, i.e. the systems are merging into one trajectory.
 *
 * This is the measurement that turns "one flow" from a metaphor into a
 * number: a single run gives both the sign (merged or not) and the rate
 * (how strongly), and the g = 0 arm gives the control (lambda_perp must then
 * come out positive, near lambda_max).
 *
 * `out_r0` / `out_r1` receive the first and last residual so the caller can
 * see the absolute collapse, not just the slope. */
double couple_sync_rate(couple_t *c, float dt, int steps,
                        float *out_r0, float *out_r1);

/* ------------------------------------------------------------------ */
/* the information layer                                               */
/* ------------------------------------------------------------------ */
/*
 * Trajectory collapse is necessary but not sufficient: two systems can be
 * close without being one -- a slow drift can hold them together for a while
 * and still let them wander independently later.  The functional definition
 * in the design doc (§9.6) is stronger and is the one to report:
 *
 *     the joint distribution must not factor:  p(A,B) != p(A) p(B)
 *
 * We measure it with the only statistic that is cheap, unbiased enough at
 * these sample counts, and directly interpretable: mutual information in bits.
 *
 *     I(A;B) = H(A) + H(B) - H(A,B)
 *
 * I = 0 means the two symbol streams carry no information about each other
 * (independent).  I > 0 means the pair is not separable -- which is the honest
 * classical statement of "they form one flow".  Do not call it entanglement;
 * §9.6 is explicit about that.
 *
 * The partition is the ternary one from ternary.h: L / C / R at +-delta on x.
 * Three bins per system, nine joint cells, so the finite-sample bias of the
 * plug-in estimator is ~ (K-1)^2 / (2 N ln 2) = 4 / (2 N ln 2), which at
 * N = 100k is 3e-5 bits -- four orders below the effect we are looking for.
 */
typedef struct {
    float    delta;
    uint32_t cnt[3][3];
    uint32_t na[3];
    uint32_t nb[3];
    uint32_t n;
} joint_t;

void   joint_init(joint_t *j, float delta);
void   joint_push(joint_t *j, float xa, float xb);

double joint_h_a(const joint_t *j);
double joint_h_b(const joint_t *j);
double joint_h_ab(const joint_t *j);
double joint_mi(const joint_t *j);        /* bits, the headline number */

/* Fraction of A's uncertainty removed by knowing B: I / H(A), in [0,1].
 * More robust to report than raw bits when the marginals drift. */
double joint_overlap(const joint_t *j);
