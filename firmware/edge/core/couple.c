#include <math.h>
#include <stddef.h>

#include "couple.h"

/* ------------------------------------------------------------------ */
/* the coupled pair                                                    */
/* ------------------------------------------------------------------ */

void couple_init(couple_t *c, float g)
{
    couple_seed(c, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f, 1.0f);
    c->g = g;
}

void couple_seed(couple_t *c,
                 float ax, float ay, float az,
                 float bx, float by, float bz)
{
    lz_init_f(&c->a, ax, ay, az);
    lz_init_f(&c->b, bx, by, bz);
    c->g         = 0.0f;
    c->one_way   = 0;
    c->resid_ema = 0.0f;
    c->steps     = 0;
}

void couple_step(couple_t *c, float dt)
{
    /* Both partners must see the state the other had at the TOP of the step.
     * Stepping a first and then handing its fresh value to b would inject a
     * half-step of lead into the coupling -- an asymmetry that shows up as a
     * small permanent offset between the two trajectories, which is exactly
     * the failure mode we would otherwise spend a day chasing. */
    const lz_state_f_t a0 = c->a;
    const lz_state_f_t b0 = c->b;

    if (c->one_way) {
        lz_step_f(&c->a, dt);                    /* driver untouched */
        lz_step_f_coupled(&c->b, &a0, dt, c->g);
    } else {
        lz_step_f_coupled(&c->a, &b0, dt, c->g);
        lz_step_f_coupled(&c->b, &a0, dt, c->g);
    }

    const float r = couple_resid(c);

    /* Exponential average with a fixed horizon of ~256 steps: fast enough to
     * watch the collapse happen, slow enough not to report the step-to-step
     * wobble as a trend. */
    c->resid_ema = (c->steps == 0) ? r : (c->resid_ema * 255.0f + r) / 256.0f;
    c->steps++;
}

float couple_resid(const couple_t *c)
{
    const float dx = c->a.x - c->b.x;
    const float dy = c->a.y - c->b.y;
    const float dz = c->a.z - c->b.z;

    return sqrtf(dx * dx + dy * dy + dz * dz);
}

double couple_sync_rate(couple_t *c, float dt, int steps,
                        float *out_r0, float *out_r1)
{
    /* Fit log(residual) against time in BINS buckets.
     *
     * A plain ln(r_end / r_start) is worthless here: with g near or below the
     * critical value the residual does not decay monotonically -- it breathes
     * with the orbit -- so a two-point estimate can come out with either sign
     * depending on where the run happened to stop. Bucketing first and then
     * regressing on log-mean removes that dependence. BINS = 32 is enough to
     * see a clean line over the two decades this experiment spans. */
    enum { BINS = 32 };
    double tb[BINS], lb[BINS];
    int    k = 0;
    double acc = 0.0;
    double racc = 0.0;
    int    cnt = 0;
    float  r_first = 0.0f;

    if (steps < 1) {
        steps = 1;
    }
    const int per = (steps / BINS < 1) ? 1 : (steps / BINS);

    for (int i = 0; i < steps; i++) {
        couple_step(c, dt);

        const float r = couple_resid(c);

        if (i == 0) {
            r_first = r;
        }
        acc  += log((double)r + 1e-12);
        racc += (double)r;
        cnt++;

        if (cnt == per && k < BINS) {
            const double rmean = (racc / (double)cnt);

            /* Stop at the float noise floor.  Once the pair has collapsed the
             * residual is a constant ~1e-7 and its log is a constant: keeping
             * those buckets would fit a line to a flat tail and report a slope
             * near zero -- "almost merged" -- for a pair that is exactly
             * merged.  Measured both ways, g = 4: -0.35 with the floor, -3.09
             * without.  Only the decay segment carries the exponent. */
            if (rmean > 1e-6) {
                tb[k] = (double)(i + 1) * (double)dt;
                lb[k] = acc / (double)cnt;
                k++;
            }
            acc  = 0.0;
            racc = 0.0;
            cnt  = 0;
        }
    }

    if (out_r0 != NULL) {
        *out_r0 = r_first;
    }
    if (out_r1 != NULL) {
        *out_r1 = couple_resid(c);
    }
    if (k < 2) {
        return 0.0;
    }

    double sx = 0.0, sy = 0.0, sxx = 0.0, sxy = 0.0;

    for (int i = 0; i < k; i++) {
        sx  += tb[i];
        sy  += lb[i];
        sxx += tb[i] * tb[i];
        sxy += tb[i] * lb[i];
    }
    const double den = (double)k * sxx - sx * sx;

    if (fabs(den) < 1e-15) {
        return 0.0;
    }
    return ((double)k * sxy - sx * sy) / den;
}

/* ------------------------------------------------------------------ */
/* the information layer                                               */
/* ------------------------------------------------------------------ */

/* The ternary partition, identical in meaning to ternary.h:
 *   0 = L (x < -delta)   1 = C (|x| <= delta)   2 = R (x > delta)
 * Reimplemented here as three comparisons rather than including ternary.h,
 * because couple.c must stay compilable with nothing but chaos.c beside it --
 * the host test links exactly these two files and no others. */
static int terc(const float x, const float delta)
{
    if (x < -delta) {
        return 0;
    }
    if (x > delta) {
        return 2;
    }
    return 1;
}

void joint_init(joint_t *j, float delta)
{
    j->delta = delta;
    j->n     = 0;
    for (int a = 0; a < 3; a++) {
        j->na[a] = 0;
        j->nb[a] = 0;
        for (int b = 0; b < 3; b++) {
            j->cnt[a][b] = 0;
        }
    }
}

void joint_push(joint_t *j, float xa, float xb)
{
    const int a = terc(xa, j->delta);
    const int b = terc(xb, j->delta);

    j->cnt[a][b]++;
    j->na[a]++;
    j->nb[b]++;
    j->n++;
}

/* Shannon entropy in bits of a 3-bin histogram. */
static double h3(const uint32_t *c, uint32_t n)
{
    double h = 0.0;

    if (n == 0u) {
        return 0.0;
    }
    for (int i = 0; i < 3; i++) {
        if (c[i] != 0u) {
            const double p = (double)c[i] / (double)n;

            h -= p * (log(p) / log(2.0));
        }
    }
    return h;
}

double joint_h_a(const joint_t *j)
{
    return h3(j->na, j->n);
}

double joint_h_b(const joint_t *j)
{
    return h3(j->nb, j->n);
}

double joint_h_ab(const joint_t *j)
{
    double h = 0.0;

    if (j->n == 0u) {
        return 0.0;
    }
    for (int a = 0; a < 3; a++) {
        for (int b = 0; b < 3; b++) {
            if (j->cnt[a][b] != 0u) {
                const double p = (double)j->cnt[a][b] / (double)j->n;

                h -= p * (log(p) / log(2.0));
            }
        }
    }
    return h;
}

double joint_mi(const joint_t *j)
{
    const double mi = joint_h_a(j) + joint_h_b(j) - joint_h_ab(j);

    /* The plug-in estimator is biased upward by ~(K-1)^2 / (2 N ln 2); with
     * K = 3 and N ~ 1e5 that is 3e-5 bits, well below any effect worth
     * reporting, but a run of a few hundred samples would be dominated by it.
     * Clamping at zero keeps the control arm honest: "independent" must be
     * able to read exactly 0, not a small positive number. */
    return (mi > 0.0) ? mi : 0.0;
}

double joint_overlap(const joint_t *j)
{
    const double ha = joint_h_a(j);

    if (ha <= 1e-12) {
        return 0.0;
    }
    return joint_mi(j) / ha;
}
