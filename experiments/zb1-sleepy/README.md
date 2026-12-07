# ZB1 睡眠终端 — Zigbee 变体

- **协议**：Zigbee
- **功耗策略**：官方 `light_sleep_end_device` 配置（PM + tickless + 802.15.4 掉电，5s 轮询）
- **一键编译**：`./build.sh`（Linux 构建机，ESP-IDF v6.1）
- **烧录**：`esptool` 烧 `firmware-zigbee/build/zb1/` 四个 bin

## 实测（600 s）

| 平均电流 | 能耗 | 上报 |
| --- | --- | --- |
| 0.79 mA | 0.635 mWh | 已上报 |

> 完整对比见 [docs/RESULTS-ALL.md](../../docs/RESULTS-ALL.md)