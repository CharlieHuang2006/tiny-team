#pragma once

#include <stdint.h>
#include <stdbool.h>

/*
 * ESP-MESH 组网骨架（mini-team 的无线层）。
 * 经典 ESP32 = root（中间人），两块 S3 = child（叶子）。
 * 自组网（无路由器），root 自己开 AP。
 */

#define MESH_ID_LEN   6
#define MESH_AP_PASS  "changeme"      /* root AP 密码（≥8 字符） */
#define MESH_MAX_LAYER 3
#define MESH_CHANNEL  1   /* 无路由器自组网，必须显式指定信道（自动选信道依赖路由器） */

/* 团队 mesh ID（6 字节，三块板子必须相同才能组网） */
extern const uint8_t MESH_ID[MESH_ID_LEN];

/* 初始化 ESP-MESH。is_root=true 作 root，false 作 child。 */
void mesh_init(bool is_root);

/* 广播一条 JSON 消息给所有 mesh 节点。 */
void mesh_broadcast(const char *data, int len);

/* S2-05: give one child a line, not both. */
void mesh_send_unit(char unit, const char *data, int len);

/* 非阻塞接收一条 mesh 消息（来自 root 或其他节点）。返回接收字节数，0 = 无消息。 */
int mesh_poll_rx(char *buf, int max_len);

/* T-10：阻塞等消息。main.c / bench_main.c 的 RX 任务用它（timeout>0）常驻等，
 * 不再靠 1 s 的节拍去“碰”队列。dcf00ba 的 mesh.h 里没有这一行 —— 这不是 T-14/T-15
 * 的诊断改动，而是 T-10 抽出来的 API，T-16 提交时漏带（T-17a 补上，见回报 §11）。 */
int mesh_wait_rx(char *buf, int max_len, int timeout_ms);

/* S2-10：同上，并告诉调用者是哪一块板（'A'/'B'，别的 0）。
 *
 * 双跑必须知道两条回包各自是谁的，而 MTR 帧里没有 unit 字段 —— S2-09 单板跑
 * 时不需要，现在需要了。sender 就在 esp_now 的 recv info 里，不额外占带宽，
 * 也不改任何线上字节。 */
int mesh_wait_rx_from(char *buf, int max_len, int timeout_ms, char *unit_out);

