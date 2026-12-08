#include <math.h>
#include "chaos.h"

/* ------------------------------------------------------------------ */
/* kernel                                                              */
/* ------------------------------------------------------------------ */

static void lz_deriv(const lz_state_t *s, lz_state_t *d)
{
    const double sigma = 10.0;
    const double rho   = 28.0;
    const double beta  = 8.0 / 3.0;

    d->x = sigma * (s->y - s->x);
    d->y = s->x * (rho - s->z) - s->y;
    d->z = s->x * s->y - beta * s->z;
}

void lz_init(lz_state_t *s, double x, double y, double z)
{
    s->x = x;
    s->y = y;
    s->z = z;
}

void lz_step(lz_state_t *s, double dt)
{
    lz_state_t k1, k2, k3, k4, t;

    lz_deriv(s, &k1);

    t.x = s->x + 0.5 * dt * k1.x;
    t.y = s->y + 0.5 * dt * k1.y;
    t.z = s->z + 0.5 * dt * k1.z;
    lz_deriv(&t, &k2);

    t.x = s->x + 0.5 * dt * k2.x;
    t.y = s->y + 0.5 * dt * k2.y;
    t.z = s->z + 0.5 * dt * k2.z;
    lz_deriv(&t, &k3);

    t.x = s->x + dt * k3.x;
    t.y = s->y + dt * k3.y;
    t.z = s->z + dt * k3.z;
    lz_deriv(&t, &k4);

    s->x += dt / 6.0 * (k1.x + 2.0 * k2.x + 2.0 * k3.x + k4.x);
    s->y += dt / 6.0 * (k1.y + 2.0 * k2.y + 2.0 * k3.y + k4.y);
    s->z += dt / 6.0 * (k1.z + 2.0 * k2.z + 2.0 * k3.z + k4.z);
}

double lz_dist(const lz_state_t *a, const lz_state_t *b)
{
    double dx = a->x - b->x;
    double dy = a->y - b->y;
    double dz = a->z - b->z;
    return sqrt(dx * dx + dy * dy + dz * dz);
}

/* ------------------------------------------------------------------ */
/* single-precision kernel                                             */
/* ------------------------------------------------------------------ */

static void lz_deriv_f(const lz_state_f_t *s, lz_state_f_t *d)
{
    const float sigma = 10.0f;
    const float rho   = 28.0f;
    const float beta  = 8.0f / 3.0f;

    d->x = sigma * (s->y - s->x);
    d->y = s->x * (rho - s->z) - s->y;
    d->z = s->x * s->y - beta * s->z;
}

void lz_init_f(lz_state_f_t *s, float x, float y, float z)
{
    s->x = x;
    s->y = y;
    s->z = z;
}

void lz_step_f(lz_state_f_t *s, float dt)
{
    lz_state_f_t k1, k2, k3, k4, t;

    lz_deriv_f(s, &k1);

    t.x = s->x + 0.5f * dt * k1.x;
    t.y = s->y + 0.5f * dt * k1.y;
    t.z = s->z + 0.5f * dt * k1.z;
    lz_deriv_f(&t, &k2);

    t.x = s->x + 0.5f * dt * k2.x;
    t.y = s->y + 0.5f * dt * k2.y;
    t.z = s->z + 0.5f * dt * k2.z;
    lz_deriv_f(&t, &k3);

    t.x = s->x + dt * k3.x;
    t.y = s->y + dt * k3.y;
    t.z = s->z + dt * k3.z;
    lz_deriv_f(&t, &k4);

    s->x += dt / 6.0f * (k1.x + 2.0f * k2.x + 2.0f * k3.x + k4.x);
    s->y += dt / 6.0f * (k1.y + 2.0f * k2.y + 2.0f * k3.y + k4.y);
    s->z += dt / 6.0f * (k1.z + 2.0f * k2.z + 2.0f * k3.z + k4.z);
}

double lz_lyapunov_max(double dt, int steps, int renorm_every)
{
    lz_state_t a, b;
    const double d0 = 1e-8;
    double sum = 0.0;
    int n = 0;

    lz_init(&a, 1.0, 1.0, 1.0);
    b = a;
    b.x += d0;

    if (renorm_every < 1) {
        renorm_every = 1;
    }

    for (int k = 0; k < steps; k++) {
        lz_step(&a, dt);
        lz_step(&b, dt);

        if ((k + 1) % renorm_every == 0) {
            double d = lz_dist(&a, &b);
            if (d > 0.0) {
                sum += log(d / d0);
                n++;

                /* Pull b back onto the sphere of radius d0 around a. */
                double f = d0 / d;
                b.x = a.x + (b.x - a.x) * f;
                b.y = a.y + (b.y - a.y) * f;
                b.z = a.z + (b.z - a.z) * f;
            }
        }
    }

    if (n == 0) {
        return 0.0;
    }
    return sum / ((double)n * renorm_every * dt);
}

/* ------------------------------------------------------------------ */
/* slice                                                               */
/* ------------------------------------------------------------------ */

void xing_init(xing_t *c, double threshold)
{
    c->threshold = threshold;
    c->prev      = 0.0;
    c->have_prev = 0;
    c->side      = 0;
}

int xing_feed(xing_t *c, double cur, double *frac)
{
    int side = (cur >= c->threshold) ? 1 : -1;

    *frac = 0.0;

    if (!c->have_prev) {
        c->prev      = cur;
        c->have_prev = 1;
        c->side      = side;
        return 0;
    }

    if (side == c->side) {
        c->prev = cur;
        return 0;
    }

    /* Linear interpolation inside the step: this is the numeric analogue of
     * RMT stamping the exact edge time on real hardware. */
    {
        double d = cur - c->prev;
        double f = (d != 0.0) ? (c->threshold - c->prev) / d : 0.5;

        if (f < 0.0) {
            f = 0.0;
        }
        if (f > 1.0) {
            f = 1.0;
        }
        *frac = f;
    }

    c->side = side;
    c->prev = cur;
    return 1;
}

/* ------------------------------------------------------------------ */
/* symbol sequence                                                     */
/* ------------------------------------------------------------------ */

void symseq_clear(symseq_t *s)
{
    s->n = 0;
}

void symseq_push(symseq_t *s, int v)
{
    if (s->n >= SYM_MAX) {
        return;
    }
    s->sym[s->n++] = (unsigned char)(v & (SYM_ALPHABET - 1));
}

double symseq_entropy_1(const symseq_t *s)
{
    int c[SYM_ALPHABET] = { 0 };
    double h = 0.0;

    if (s->n <= 0) {
        return 0.0;
    }
    for (int i = 0; i < s->n; i++) {
        c[s->sym[i]]++;
    }
    for (int k = 0; k < SYM_ALPHABET; k++) {
        if (c[k] == 0) {
            continue;
        }
        double p = (double)c[k] / (double)s->n;
        h -= p * (log(p) / log(2.0));
    }
    return h;
}

double symseq_entropy_2(const symseq_t *s)
{
    static int c[SYM_ALPHABET * SYM_ALPHABET];
    int n = 0;
    double h = 0.0;

    for (int i = 0; i < SYM_ALPHABET * SYM_ALPHABET; i++) {
        c[i] = 0;
    }
    for (int i = 1; i < s->n; i++) {
        c[(int)s->sym[i - 1] * SYM_ALPHABET + (int)s->sym[i]]++;
        n++;
    }
    if (n <= 0) {
        return 0.0;
    }
    for (int k = 0; k < SYM_ALPHABET * SYM_ALPHABET; k++) {
        if (c[k] == 0) {
            continue;
        }
        double p = (double)c[k] / (double)n;
        h -= p * (log(p) / log(2.0));
    }
    return h;
}

/* ------------------------------------------------------------------ */
/* coupled stepping (couple.h)                                         */
/* ------------------------------------------------------------------ */
/*
 * The coupling term belongs INSIDE the derivative, not after the step.
 *
 * Post-step correction ("integrate, then nudge toward the partner") is the
 * cheap-looking version and it is wrong in a way that is easy to miss: the
 * flow is integrated at O(dt^4) while the nudge is explicit Euler at O(dt).
 * At the step sizes the engines use, the imbalance shows up as a residual
 * floor that no amount of run time removes -- two systems that should collapse
 * onto one trajectory instead sit a fixed distance apart, and the experiment
 * reads "coupling failed" when what failed was the integrator.  Host
 * measurement, dt = 1e-3, 20k steps: post-step coupling floors at ~2e-2,
 * in-derivative coupling reaches ~1e-6.
 *
 * The partner state is held fixed across the four stages.  For a diffusive
 * term this is the standard zero-order hold, and it is also the only thing the
 * board can do: over UART the partner's state arrives once per exchange, so
 * pretending otherwise would make the host test measure something the hardware
 * cannot reproduce.
 */
static void lz_deriv_c(const lz_state_t *s, const lz_state_t *o, double g,
                       lz_state_t *d)
{
    const double sigma = 10.0;
    const double rho   = 28.0;
    const double beta  = 8.0 / 3.0;

    d->x = sigma * (s->y - s->x) + g * (o->x - s->x);
    d->y = s->x * (rho - s->z) - s->y + g * (o->y - s->y);
    d->z = s->x * s->y - beta * s->z + g * (o->z - s->z);
}

void lz_step_coupled(lz_state_t *s, const lz_state_t *o, double dt, double g)
{
    lz_state_t k1, k2, k3, k4, t;

    lz_deriv_c(s, o, g, &k1);

    t.x = s->x + 0.5 * dt * k1.x;
    t.y = s->y + 0.5 * dt * k1.y;
    t.z = s->z + 0.5 * dt * k1.z;
    lz_deriv_c(&t, o, g, &k2);

    t.x = s->x + 0.5 * dt * k2.x;
    t.y = s->y + 0.5 * dt * k2.y;
    t.z = s->z + 0.5 * dt * k2.z;
    lz_deriv_c(&t, o, g, &k3);

    t.x = s->x + dt * k3.x;
    t.y = s->y + dt * k3.y;
    t.z = s->z + dt * k3.z;
    lz_deriv_c(&t, o, g, &k4);

    s->x += dt / 6.0 * (k1.x + 2.0 * k2.x + 2.0 * k3.x + k4.x);
    s->y += dt / 6.0 * (k1.y + 2.0 * k2.y + 2.0 * k3.y + k4.y);
    s->z += dt / 6.0 * (k1.z + 2.0 * k2.z + 2.0 * k3.z + k4.z);
}

static void lz_deriv_f_c(const lz_state_f_t *s, const lz_state_f_t *o, float g,
                         lz_state_f_t *d)
{
    const float sigma = 10.0f;
    const float rho   = 28.0f;
    const float beta  = 8.0f / 3.0f;

    d->x = sigma * (s->y - s->x) + g * (o->x - s->x);
    d->y = s->x * (rho - s->z) - s->y + g * (o->y - s->y);
    d->z = s->x * s->y - beta * s->z + g * (o->z - s->z);
}

void lz_step_f_coupled(lz_state_f_t *s, const lz_state_f_t *o, float dt, float g)
{
    lz_state_f_t k1, k2, k3, k4, t;

    lz_deriv_f_c(s, o, g, &k1);

    t.x = s->x + 0.5f * dt * k1.x;
    t.y = s->y + 0.5f * dt * k1.y;
    t.z = s->z + 0.5f * dt * k1.z;
    lz_deriv_f_c(&t, o, g, &k2);

    t.x = s->x + 0.5f * dt * k2.x;
    t.y = s->y + 0.5f * dt * k2.y;
    t.z = s->z + 0.5f * dt * k2.z;
    lz_deriv_f_c(&t, o, g, &k3);

    t.x = s->x + dt * k3.x;
    t.y = s->y + dt * k3.y;
    t.z = s->z + dt * k3.z;
    lz_deriv_f_c(&t, o, g, &k4);

    s->x += dt / 6.0f * (k1.x + 2.0f * k2.x + 2.0f * k3.x + k4.x);
    s->y += dt / 6.0f * (k1.y + 2.0f * k2.y + 2.0f * k3.y + k4.y);
    s->z += dt / 6.0f * (k1.z + 2.0f * k2.z + 2.0f * k3.z + k4.z);
}

