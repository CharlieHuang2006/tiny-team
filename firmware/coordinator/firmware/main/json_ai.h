#pragma once

/*
 * JSON 型 AI：轻量推理/决策。认知（特征）→ 处理（声/音主导判断）→ 决策（输出 JSON）。
 * 分类：music（音乐）/ voice（语音）/ noise（噪音）/ silence（静音）/ mixed（混合）。
 * 决策：listen（听）/ attend（关注）/ ignore（忽略）/ rest（休息）/ record（记录）。
 */
typedef struct {
    char  class_[16];    /* "music" / "voice" / "noise" / "silence" / "mixed" */
    float confidence;    /* 置信度 [0,1] */
    char  decision[16];  /* "listen" / "attend" / "ignore" / "rest" / "record" */
} json_ai_result_t;

/* 多分类决策（含能量，区分静音）。 */
void json_ai_decide2(float tone, float noise, float energy, float h1, float lorenz_x, json_ai_result_t *out);

/* 处理一个 JSON 问题字符串，返回 JSON 回答。
 * 输入形如 {"tone":0.9,"noise":0.1,"energy":0.5,"h1":0.7,"lorenz_x":5.0}
 * 缺省字段用中性值。 */
const char *json_ai_ask(const char *json_question, char *buf, int buflen);

/* 把决策结果序列化成 JSON 字符串。 */
const char *json_ai_to_json(const json_ai_result_t *r, char *buf, int buflen);
