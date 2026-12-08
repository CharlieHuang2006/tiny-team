#include "mesh.h"

#include <string.h>
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_mesh.h"
#include "esp_wifi_default.h"
#include "nvs_flash.h"
#include "esp_netif.h"
#include "esp_event.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "mesh";

/* 团队 mesh ID：6 字节，三块板子必须相同才能组网 */
const uint8_t MESH_ID[MESH_ID_LEN] = { 0x02, 0x00, 0x00, 0x00, 0x00, 0x04 };  /* "TMNTEA" */

static void mesh_event_handler(void *arg, esp_event_base_t event_base,
                               int32_t event_id, void *event_data)
{
    switch (event_id) {
    case MESH_EVENT_STARTED:
        ESP_LOGI(TAG, "mesh started");
        break;
    case MESH_EVENT_ROOT_ADDRESS: {
        mesh_event_root_address_t *ra = (mesh_event_root_address_t *)event_data;
        ESP_LOGI(TAG, "root address: %02x:%02x:%02x:%02x:%02x:%02x",
                 ra->addr[0], ra->addr[1], ra->addr[2],
                 ra->addr[3], ra->addr[4], ra->addr[5]);
        break;
    }
    case MESH_EVENT_CHILD_CONNECTED: {
        mesh_event_child_connected_t *conn = (mesh_event_child_connected_t *)event_data;
        ESP_LOGI(TAG, "child connected: %02x:%02x:%02x:%02x:%02x:%02x",
                 conn->mac[0], conn->mac[1], conn->mac[2],
                 conn->mac[3], conn->mac[4], conn->mac[5]);
        break;
    }
    case MESH_EVENT_NO_PARENT_FOUND:
        ESP_LOGI(TAG, "no parent found（自组网 root）");
        break;
    case MESH_EVENT_LAYER_CHANGE: {
        mesh_event_layer_change_t *lc = (mesh_event_layer_change_t *)event_data;
        ESP_LOGI(TAG, "layer change -> %d", lc->new_layer);
        break;
    }
    default:
        ESP_LOGI(TAG, "mesh event id=%ld", (long)event_id);
        break;
    }
}

void mesh_init(bool is_root)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }

    /* mesh 专用网络接口（sta + softAP） */
    esp_netif_init();
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_t *netif_sta = NULL;
    ESP_ERROR_CHECK(esp_netif_create_default_wifi_mesh_netifs(&netif_sta, NULL));

    wifi_init_config_t wifi_cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wifi_cfg));
    esp_wifi_set_storage(WIFI_STORAGE_FLASH);
    esp_wifi_set_ps(WIFI_PS_NONE);
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_ERROR_CHECK(esp_mesh_init());
    ESP_ERROR_CHECK(esp_event_handler_register(MESH_EVENT, ESP_EVENT_ANY_ID, &mesh_event_handler, NULL));
    esp_mesh_set_topology(MESH_TOPO_TREE);
    esp_mesh_set_max_layer(MESH_MAX_LAYER);
    esp_mesh_set_vote_percentage(1);
    esp_mesh_set_xon_qsize(128);
    esp_mesh_set_ap_authmode(WIFI_AUTH_WPA2_PSK);
    esp_mesh_disable_ps();
    esp_mesh_set_ap_assoc_expire(10);

    mesh_cfg_t cfg = MESH_INIT_CONFIG_DEFAULT();
    /* root 固定信道（无路由器必须显式指定）；child 用 0 自动扫描找 root。 */
    cfg.channel = is_root ? MESH_CHANNEL : 0;
    /* 无真实路由器：必须给一个非空 SSID（mesh 库强制 ssid_len>=1），
       root 会尝试连接这个不存在的路由器，连不上仍作为 root 开 AP 工作。 */
    cfg.router.ssid_len = 4;
    memcpy(cfg.router.ssid, "NONE", 4);
    memcpy(cfg.router.password, MESH_AP_PASS, strlen(MESH_AP_PASS));
    cfg.mesh_ap.max_connection = 6;
    cfg.mesh_ap.nonmesh_max_connection = 0;
    memcpy(cfg.mesh_ap.password, MESH_AP_PASS, strlen(MESH_AP_PASS));
    memcpy((uint8_t *)&cfg.mesh_id, MESH_ID, MESH_ID_LEN);

    esp_err_t cfg_err = esp_mesh_set_config(&cfg);
    ESP_LOGI(TAG, "esp_mesh_set_config 返回: %s (0x%x)", esp_err_to_name(cfg_err), cfg_err);

    if (is_root) {
        esp_mesh_fix_root(true);             /* 固定为 root（中间人） */
        esp_mesh_set_type(MESH_ROOT);        /* 显式设为 root 节点 */
    }

    esp_err_t start_err = esp_mesh_start();
    ESP_LOGI(TAG, "esp_mesh_start 返回: %s (0x%x)", esp_err_to_name(start_err), start_err);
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

    if (esp_mesh_is_root()) {
        /* root：遍历路由表，单播给每个 child（官方 internal_communication 的做法）。
         * to=NULL 的广播在 root 侧会回环给 root 自己、却到不了 child。 */
        mesh_addr_t rt[32];
        int         rt_size = 0;
        if (esp_mesh_get_routing_table(rt, sizeof(rt), &rt_size) == ESP_OK) {
            for (int i = 0; i < rt_size; i++) {
                esp_err_t err = esp_mesh_send(&rt[i], &mdata, MESH_DATA_P2P, NULL, 0);
                /* A silent send failure looks exactly like a lost reply from
                 * the other end, which is how the 255 B line stayed confusing
                 * for a whole session; say it out loud instead. */
                if (err != ESP_OK) {
                    ESP_LOGW(TAG, "mesh send %d B failed: %s", len, esp_err_to_name(err));
                }
            }
        }
    } else {
        /* child：to=NULL 表示发给 root（child→root 已验证可用） */
        esp_err_t err = esp_mesh_send(NULL, &mdata, MESH_DATA_P2P, NULL, 0);
        if (err != ESP_OK) {
            ESP_LOGW(TAG, "mesh send %d B failed: %s", len, esp_err_to_name(err));
        }
    }
}

int mesh_poll_rx(char *buf, int max_len)
{
    mesh_addr_t from;
    mesh_data_t mdata = {
        .data = (uint8_t *)buf,
        .size = (uint16_t)max_len,
        .proto = MESH_PROTO_BIN,
        .tos = MESH_TOS_P2P,
    };
    int flag = 0;
    esp_err_t err = esp_mesh_recv(&from, &mdata, 0, &flag, NULL, 0);
    if (err != ESP_OK) {
        return 0;
    }
    return mdata.size;
}

