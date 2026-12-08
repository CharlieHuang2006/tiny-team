#include "tinyml.h"
#include <math.h>

void tinyml_init(tinyml_t *m)
{
    m->w[0] = 0.0f;
    m->w[1] = 0.0f;
    m->w[2] = 0.0f;
    m->b = 0.0f;
}

static float sigmoid(float z)
{
    return 1.0f / (1.0f + expf(-z));
}

float tinyml_forward(tinyml_t *m, const float *x)
{
    float z = m->b;
    for (int i = 0; i < 3; i++) {
        z += m->w[i] * x[i];
    }
    return sigmoid(z);
}

void tinyml_train(tinyml_t *m, const float *x, float target, float lr)
{
    float y = tinyml_forward(m, x);
    float err = y - target;            /* MSE 损失对 y 的导数 */
    float d = err * y * (1.0f - y);    /* 乘 sigmoid 导数 */
    for (int i = 0; i < 3; i++) {
        m->w[i] -= lr * d * x[i];
    }
    m->b -= lr * d;
}
