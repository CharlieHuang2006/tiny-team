#include "wave_drive.h"

static void wl_deriv(const wave_lorenz_t *w, lz_state_f_t *d)
{
    const float sigma = 10.0f;
    const float rho   = 28.0f;
    const float beta  = 8.0f / 3.0f;

    d->x = sigma * (w->s.y - w->s.x) + w->a * w->wave;
    d->y = w->s.x * (rho - w->s.z) - w->s.y;
    d->z = w->s.x * w->s.y - beta * w->s.z;
}

void wave_lorenz_init(wave_lorenz_t *w, float a)
{
    lz_init_f(&w->s, 1.0f, 1.0f, 1.0f);
    w->wave = 0.0f;
    w->a = a;
}

void wave_lorenz_step(wave_lorenz_t *w, float dt)
{
    lz_state_f_t k1, k2, k3, k4, t;

    /* 声波 w(t) 在一步内保持不变（零阶保持，与 chaos.c 的 partner state 一致） */

    wl_deriv(w, &k1);
    t.x = w->s.x + 0.5f * dt * k1.x;
    t.y = w->s.y + 0.5f * dt * k1.y;
    t.z = w->s.z + 0.5f * dt * k1.z;
    {
        wave_lorenz_t m = *w;
        m.s = t;
        wl_deriv(&m, &k2);
    }
    t.x = w->s.x + 0.5f * dt * k2.x;
    t.y = w->s.y + 0.5f * dt * k2.y;
    t.z = w->s.z + 0.5f * dt * k2.z;
    {
        wave_lorenz_t m = *w;
        m.s = t;
        wl_deriv(&m, &k3);
    }
    t.x = w->s.x + dt * k3.x;
    t.y = w->s.y + dt * k3.y;
    t.z = w->s.z + dt * k3.z;
    {
        wave_lorenz_t m = *w;
        m.s = t;
        wl_deriv(&m, &k4);
    }

    w->s.x += dt / 6.0f * (k1.x + 2.0f * k2.x + 2.0f * k3.x + k4.x);
    w->s.y += dt / 6.0f * (k1.y + 2.0f * k2.y + 2.0f * k3.y + k4.y);
    w->s.z += dt / 6.0f * (k1.z + 2.0f * k2.z + 2.0f * k3.z + k4.z);
}
