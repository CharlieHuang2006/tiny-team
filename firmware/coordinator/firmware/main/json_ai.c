#include "json_ai.h"
#include "cJSON.h"
#include <stdio.h>
#include <string.h>

/* 认知 → 处理 → 决策（4 类 + 静音） */
void json_ai_decide2(float tone, float noise, float energy, float h1, float lorenz_x, json_ai_result_t *out)
{
    /* 静音：能量极低，什么都没听到 */
    if (energy < 0.005f) {
        strcpy(out->class_, "silence");
        out->confidence = 0.95f;
        strcpy(out->decision, "rest");
        return;
    }

    /* Lorenz 混沌状态（自然算力）给边界加一点介质扰动 */
    float bias = (lorenz_x > 0.0f) ? 0.05f : -0.05f;
    float tone_adj = tone + bias;

    if (tone_adj > 0.7f) {
        /* 音主导、主频集中 → 音乐 → 听 */
        strcpy(out->class_, "music");
        out->confidence = tone_adj > 1.0f ? 1.0f : tone_adj;
        strcpy(out->decision, "listen");
    } else if (tone_adj > 0.4f) {
        /* 有谐波但有变化 → 语音 → 关注 */
        strcpy(out->class_, "voice");
        out->confidence = tone_adj;
        strcpy(out->decision, "attend");
    } else if (noise > 0.7f) {
        /* 声主导、宽带杂波 → 噪音 → 忽略 */
        strcpy(out->class_, "noise");
        out->confidence = noise > 1.0f ? 1.0f : noise;
        strcpy(out->decision, "ignore");
    } else {
        /* 声/音交织 → 混合 → 记录 */
        strcpy(out->class_, "mixed");
        out->confidence = (tone > noise) ? tone : noise;
        strcpy(out->decision, "record");
    }
}

/* 处理 JSON 问题字符串，返回 JSON 回答。 */
const char *json_ai_ask(const char *json_question, char *buf, int buflen)
{
    cJSON *q = cJSON_Parse(json_question);
    if (q == NULL) {
        snprintf(buf, buflen, "{\"error\":\"bad json\"}");
        return buf;
    }

    float tone = 0.5f, noise = 0.5f, energy = 0.5f, h1 = 1.0f, lorenz_x = 0.0f;
    cJSON *item;
    if ((item = cJSON_GetObjectItem(q, "tone")) && cJSON_IsNumber(item)) tone = (float)item->valuedouble;
    if ((item = cJSON_GetObjectItem(q, "noise")) && cJSON_IsNumber(item)) noise = (float)item->valuedouble;
    if ((item = cJSON_GetObjectItem(q, "energy")) && cJSON_IsNumber(item)) energy = (float)item->valuedouble;
    if ((item = cJSON_GetObjectItem(q, "h1")) && cJSON_IsNumber(item)) h1 = (float)item->valuedouble;
    if ((item = cJSON_GetObjectItem(q, "lorenz_x")) && cJSON_IsNumber(item)) lorenz_x = (float)item->valuedouble;

    json_ai_result_t r;
    json_ai_decide2(tone, noise, energy, h1, lorenz_x, &r);
    json_ai_to_json(&r, buf, buflen);

    cJSON_Delete(q);
    return buf;
}

const char *json_ai_to_json(const json_ai_result_t *r, char *buf, int buflen)
{
    cJSON *root = cJSON_CreateObject();
    cJSON_AddStringToObject(root, "class", r->class_);
    cJSON_AddNumberToObject(root, "confidence", r->confidence);
    cJSON_AddStringToObject(root, "decision", r->decision);
    char *s = cJSON_PrintUnformatted(root);
    if (s) {
        snprintf(buf, buflen, "%s", s);
        cJSON_free(s);
    } else {
        snprintf(buf, buflen, "{}");
    }
    cJSON_Delete(root);
    return buf;
}

