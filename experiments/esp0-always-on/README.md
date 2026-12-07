# ESP0 常在线 — ESPHome 变体

- **协议**：ESPHome / Wi-Fi
- **功耗策略**：`power_save_mode: none`
- **一键编译**：`.\compile.ps1`
- **烧录**：`esptool` 烧 `firmware.factory.bin` @ 0x0

## 实测（600 s）

| 平均电流 | 能耗 | 上报 |
| --- | --- | --- |
| 89.3 mA | 72.10 mWh | 已上报 |

> 完整对比见 [docs/RESULTS-ALL.md](../../docs/RESULTS-ALL.md)