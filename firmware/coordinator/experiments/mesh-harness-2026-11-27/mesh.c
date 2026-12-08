#include "mesh.h"

#include <string.h>
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_mesh.h"
#include "nvs_flash.h"
#include "esp_netif.h"

static const char *TAG = "mesh";

/* 团队 mesh ID：用「三元」的 ASCII 码（3 元 = 0x33 0x59 0x55... 取 6 字节可辨识值） */
const uint8_t MESH_ID[MESH_ID_LEN] = { 0x54, 0x4D, 0x4E, 0x54, 0x45, 0x41 };  /* "TMNTEA" */

void mesh_init(bool is_root)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }

    esp_netif_init();
    esp_event_loop_create_default();

    wifi_init_config_t wifi_cfg = WIFI_INIT_CONFIG_DEFAULT();
    esp_wifi_init(&wifi_cfg);
    esp_wifi_set_storage(WIFI_STORAGE_FLASH);
    esp_wifi_set_mode(WIFI_MODE_STA);
    esp_wifi_start();

    mesh_cfg_t cfg = MESH_INIT_CONFIG_DEFAULT();
    cfg.channel = MESH_CHANNEL;
    cfg.router.ssid_len = 0;                 /* 自组网，无上级路由器 */
    cfg.mesh_ap.max_connection = 6;
    cfg.mesh_ap.password = (uint8_t *)MESH_AP_PASS;
    cfg.mesh_ap.nonmesh_max_connection = 0;
    memcpy((uint8_t *)&cfg.mesh_id, MESH_ID, MESH_ID_LEN);

    esp_mesh_init();
    esp_mesh_set_config(&cfg);

    if (is_root) {
        esp_mesh_fix_root(true);             /* 固定为 root（中间人） */
    }

    esp_mesh_start();
    ESP_LOGI(TAG, "ESP-MESH 启动，角色=%s，mesh_id=%.*s",
             is_root ? "root(中间人)" : "child(S3)",
             MESH_ID_LEN, (const char *)MESH_ID);
}

void mesh_broadcast(const char *data, int len)
{
    mesh_data_t mdata = {
        .data = (uint8_t *)data,
        .size = len,
        .proto = MESH_PROTO_BIN,
        .tos = MESH_TOS_P2P,
    };
    esp_err_t err = esp_mesh_send(NULL, &mdata, MESH_DATA_P2P, NULL, 0);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "mesh_broadcast 失败: %s", esp_err_to_name(err));
    }
}
