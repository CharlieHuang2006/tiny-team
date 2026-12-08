# ESP-MESH 无路由器 root 调试（成功/失败对照）

中间人（经典 ESP32）组网的完整调试记录。按「成功/失败对照」规矩存储。

## ❌ 失败案例 1：router.ssid_len=0（想表达"无路由器"）

- **输入**：`cfg.router.ssid_len = 0`（直觉：没路由器就把 SSID 长度设为 0）
- **动作**：`esp_mesh_set_config` 返回 `ESP_ERR_MESH_ARGUMENT` (0x4008)，`esp_mesh_start` 返回 `ESP_ERR_MESH_NOT_CONFIG` (0x4003)，mesh 完全没启动，`layer=-1`，没有任何 MESH_EVENT 触发
- **判别变量**：`router.ssid_len`（0 → 4）

**根因**（反汇编 `mesh_io.o` 的 `mesh_set_router` 确认）：mesh 库对 `ssid_len` 做了
`if (ssid_len < 1 || ssid_len > 32)` 的范围检查，`ssid_len=0` 直接落入错误分支，打印
`invalid router settings, ssid_len:0` 并返回错误。**SSID 不能为空。**

## ✅ 成功案例：假 SSID "NONE"

- **输入**：`ssid_len=4, ssid="NONE", password="changeme"`（一个不存在的假路由器）
- **动作**：`set_config` 返回 `ESP_OK`，`mesh started`，`is_root=1 layer=1`，root 成功开 AP
- **判别变量**：`router.ssid`（空 → "NONE"）

**结果**：root 建立成功。它反复尝试连接假路由器 "NONE"（`disconnected reason:201`，
约 3 秒一次），连不上但仍作为 root 开 AP 让 child 连接。这是预期行为，不影响组网。

## ❌ 失败案例 2：root 用 to=NULL 广播，child 收不到

- **输入**：`esp_mesh_send(NULL, &mdata, MESH_DATA_P2P, NULL, 0)`（直觉：to=NULL = 广播给所有节点）
- **动作**：root 广播后，**root 自己收到回环**（[mesh] 打印 task），但**两块 child 都收不到**（S3 串口无 "mesh task" 日志，无 result 回传）
- **判别变量**：`esp_mesh_send` 的 `to` 参数（NULL 广播 → 路由表逐条单播）

**根因**：ESP-MESH 的 `to=NULL` 广播在 root 侧会回环给 root 自己、却到不了 child。
官方 `internal_communication` 示例的 root 发送是**遍历路由表逐条单播**，不是广播：

```c
for (i = 0; i < route_table_size; i++) {
    esp_mesh_send(&route_table[i], &data, MESH_DATA_P2P, NULL, 0);
}
```

**修复**：`mesh_broadcast` 加 root/child 分支——root 遍历路由表单播，child 才用 `to=NULL` 发 root。

## 关键结论（供团队复用）

> **ESP-MESH 的 root 必须配置非空 router SSID（≥1 字符）+ 非空 password（≥8 字符）。
> 无路由器自组网时，给一个不存在的假 SSID，root 连不上但仍开 AP。**
>
> **root → child 发数据要遍历路由表单播（to=NULL 广播到不了 child，只会回环 root 自己）；
> child → root 才用 to=NULL。**

## 调试过程用到的 superpowers

- **systematic-debugging**：从「mesh 事件不触发」追到「set_config 返回错误」，再反汇编
  `libmesh.a` 定位 `mesh_set_router` 的 `ssid_len` 范围检查，找到根因（不是瞎猜）。
  第二次「child 收不到 task」：对比官方 internal_communication 示例的收发实现，
  发现 root 该用路由表单播而非 to=NULL 广播。
- **verification-before-completion**：加了 `ESP_ERROR_CHECK` + 返回值日志验证每个 API 调用，
  确认 `set_config`/`start` 的真实返回值后才定位到参数问题；端到端用「发 task → 看 result」实测。

## 相关数据

- 固件：`~/esp/esp32-ternary-hud/firmware/main/mesh.c`（中间人）+ `~/esp/chaos_slice/bench/main/mesh.c`（S3）
- 关键改动：`mesh.c` 里 `cfg.router` 的假 SSID 配置 + `mesh_broadcast` 的 root 路由表单播分支
- 板子：经典 ESP32（中间人 root），串口 `/dev/cu.usbserial-COORD`

