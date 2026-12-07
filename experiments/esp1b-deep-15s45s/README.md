# ESP1b 深睡 15s/45s — ESPHome 变体（有效）

- **协议**：ESPHome / Wi-Fi
- **功耗策略**：`deep_sleep run 15s + sleep 45s`
- **一键编译**：`.\compile.ps1`
- **烧录**：`esptool` 烧 `firmware.factory.bin` @ 0x0

## 实测（600 s）

| 平均电流 | 能耗 | 上报 |
| --- | --- | --- |
| 21.1 mA | 17.03 mWh | 已上报 |

> 完整对比见 [docs/RESULTS-ALL.md](../../docs/RESULTS-ALL.md)