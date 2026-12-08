#include "json_ai.h"
#include <stdio.h>

int main(void)
{
    json_ai_result_t r;
    char buf[256];

    struct {
        float tone, noise, h1, lx;
        const char *desc;
    } cases[] = {
        {0.90f, 0.10f, 0.70f,  5.0f, "纯音乐（大提琴独奏）"},
        {0.10f, 0.90f, 1.50f, -8.0f, "纯噪音（风扇+3D打印）"},
        {0.50f, 0.50f, 1.20f,  3.0f, "声/音交织"},
        {0.62f, 0.38f, 1.05f, -2.0f, "临界（略偏音乐）"},
        {0.55f, 0.45f, 1.15f,  0.0f, "临界（略偏混合）"},
        {0.75f, 0.25f, 0.90f,  8.0f, "音乐带轻微噪声"},
    };

    printf("=== 三进制 Lorenz 上的 JSON mini AI 测试 ===\n\n");
    for (int i = 0; i < 6; i++) {
        json_ai_decide(cases[i].tone, cases[i].noise, cases[i].h1, cases[i].lx, &r);
        printf("场景 %d：%s\n", i + 1, cases[i].desc);
        printf("  输入 JSON: {\"tone\":%.2f,\"noise\":%.2f,\"h1\":%.2f,\"lorenz_x\":%.1f}\n",
               cases[i].tone, cases[i].noise, cases[i].h1, cases[i].lx);
        printf("  AI 回答:   %s\n", json_ai_to_json(&r, buf, sizeof(buf)));
        printf("\n");
    }
    return 0;
}
