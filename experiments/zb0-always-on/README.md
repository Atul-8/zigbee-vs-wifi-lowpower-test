# ZB0 常供电 — Zigbee 变体

- **协议**：Zigbee
- **功耗策略**：无省电，`RxOnWhenIdle=1`
- **一键编译**：`./build.sh`（Linux 构建机，ESP-IDF v6.1）
- **烧录**：`esptool` 烧 `firmware-zigbee/build/zb0/` 四个 bin（bootloader / partition-table / ota_data / app）

## 实测（600 s）

| 平均电流 | 能耗 | 上报 |
| --- | --- | --- |
| 57.7 mA | 46.18 mWh | 已上报 |

> 完整对比见 [docs/RESULTS-ALL.md](../../docs/RESULTS-ALL.md)