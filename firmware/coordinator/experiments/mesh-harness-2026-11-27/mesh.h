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
#define MESH_CHANNEL  1

/* 团队 mesh ID（6 字节，三块板子必须相同才能组网） */
extern const uint8_t MESH_ID[MESH_ID_LEN];

/* 初始化 ESP-MESH。is_root=true 作 root，false 作 child。 */
void mesh_init(bool is_root);

/* 广播一条 JSON 消息给所有 mesh 节点。 */
void mesh_broadcast(const char *data, int len);
