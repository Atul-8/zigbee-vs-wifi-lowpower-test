# ESP1b 深睡 10s/50s — ESPHome 变体（作废）

- **协议**：ESPHome / Wi-Fi
- **功耗策略**：`deep_sleep run 10s + sleep 50s`
- **一键编译**：`.\compile.ps1`
- **烧录**：`esptool` 烧 `firmware.factory.bin` @ 0x0

## 实测（600 s）

| 平均电流 | 能耗 | 上报 |
| --- | --- | --- |
| 14.1 mA | 11.40 mWh | 未上报（run 10s 不足以完成 5GHz 关联+DHCP+API，作废） |

> 完整对比见 [docs/RESULTS-ALL.md](../../docs/RESULTS-ALL.md)