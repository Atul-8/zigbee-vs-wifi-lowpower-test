# ESP1 浅睡 — ESPHome 变体

- **协议**：ESPHome / Wi-Fi
- **功耗策略**：`power_save_mode: light` + `esp32_power_management(enable_light_sleep)`
- **一键编译**：`.\compile.ps1`
- **烧录**：`esptool` 烧 `firmware.factory.bin` @ 0x0

## 实测（600 s）

| 平均电流 | 能耗 | 上报 |
| --- | --- | --- |
| 17.0 mA | 14.10 mWh | 已上报 |

> 完整对比见 [docs/RESULTS-ALL.md](../../docs/RESULTS-ALL.md)