# 低功耗测试实验 — Zigbee vs WiFi

[**English**](README.md) | **简体中文**

在一块小小的 **Seeed XIAO ESP32-C5** 开发板上，用同一颗 **Grove BME680**
传感器，做 **Zigbee** 与 **WiFi（ESPHome）** 两条无线路径的功耗对照。六个固件变体
——传感器采样与上报完全一致，仅无线协议与低功耗策略不同——每个在相同台架条件下
实测 600 s。

参照
**[esp-zigbee-sdk](https://github.com/espressif/esp-zigbee-sdk)** 的
`light_sleep_end_device` 低功耗例程。见 [致谢](#致谢)。

---

## 实测结果速览

| 变体 | 平均电流 | 600 s 能耗 | 上报 |
| --- | --- | --- | --- |
| Zigbee 常供电 | 57.7 mA | 46.18 mWh | ✅ |
| ESPHome 常在线 | 89.3 mA | 72.10 mWh | ✅ |
| ESPHome 浅睡 | 17.0 mA | 14.10 mWh | ✅ |
| ESPHome 深睡（15s/45s） | 21.1 mA | 17.03 mWh | ✅ |
| ESPHome 深睡（10s/50s） | 14.1 mA | 11.40 mWh | ❌ 作废（run 太短） |
| **Zigbee 睡眠终端** | **0.79 mA** | 0.635 mWh | ✅ |

**结论**：Zigbee 睡眠终端（**0.79 mA**）比 ESPHome 最省电档（浅睡 17.0 mA）低约 22 倍。
完整报告见 [`docs/RESULTS-ALL.md`](docs/RESULTS-ALL.md)。

## 实验目的

同一块 **Seeed XIAO ESP32-C5** + 同一颗 **Grove BME680**，每 60 s 采样温度/湿度/气压，
在 10 分钟窗口内比较两条无线路径的功耗。变体之间**只改协议与低功耗策略**，所有传感器
参数由 [`experiment.yaml`](experiment.yaml) 固定，并由
[`tools/check_parity.py`](tools/check_parity.py) 校验（23 项 PASS）。

## 仓库结构

```
.
├── experiments/                 六个实验 = 六个工程文件夹，各带一键编译脚本 + README
│   ├── zb0-always-on/           Zigbee 常供电
│   ├── zb1-sleepy/              Zigbee 睡眠终端
│   ├── esp0-always-on/          ESPHome 常在线
│   ├── esp1-light-sleep/        ESPHome 浅睡
│   ├── esp1b-deep-15s45s/       ESPHome 深睡（有效）
│   └── esp1b-deep-10s50s/       ESPHome 深睡（作废）
├── firmware-zigbee/             Zigbee 固件（C，ESP-IDF）
│   ├── main/                    app_main.c、zigbee_env.c、experiment_sensor.c
│   ├── components/              bme680 驱动 + zcl_units
│   ├── sdkconfig.defaults.zb0 / .zb1 / .debug
│   └── build.sh / build.ps1     一键编译（zb0 / zb1）
├── firmware-esphome/            ESPHome 配置
│   ├── variants/                esp0 / esp1 / esp1b / esp1b-10s50s / debug
│   ├── common/base.yaml         共享板级 + 传感器基座
│   ├── packages/                由 tools/gen_configs.py 生成
│   └── compile.ps1              一键编译选择器
├── tools/                       gen_configs.py、check_parity.py、analyze.py 等
├── docs/                        RESULTS-ALL.md（报告）+ 设计文档
├── experiment.yaml              受控变量唯一事实源
├── generated/parity.json        锁文件（sha256 + 决议值）
└── LICENSE                      MIT
```

## 环境要求

**Zigbee 固件**（C，ESP-IDF v6.1）—— Linux / macOS / Windows 均可编译：

- 安装 ESP-IDF v6.1 并配置 `esp32c5` target，执行 `source export.sh` 后即可编译。
- Zigbee 协议栈 `esp-zigbee-lib` 由 ESP-IDF 组件管理器在首次编译时自动拉取，
  版本由 `firmware-zigbee/dependencies.lock` 锁定。

**ESPHome 固件** — Python 3.12（Windows/Linux）：

- `pip install esphome==2026.11.2`
- 复制 `firmware-esphome/variants/secrets.example.yaml` 为
  `firmware-esphome/variants/secrets.yaml`，填 WiFi 账号密码 + API 密钥。

## 快速开始

```sh
# Zigbee 变体（Linux 构建机）
cd experiments/zb0-always-on
./build.sh                     # -> firmware-zigbee/build/zb0/{bootloader,partition-table,ota_data_initial,zb_env_sensor}.bin
cd ../zb1-sleepy
./build.sh                     # -> firmware-zigbee/build/zb1/...

# ESPHome 变体（任意主机）
cd experiments/esp0-always-on
.\compile.ps1                  # -> firmware-esphome/variants/.esphome/build/<name>/build/firmware.factory.bin
cd ../esp1-light-sleep
.\compile.ps1
```

烧录（Windows，板子进下载模式后）：

```powershell
# Zigbee（4 个 bin）
esptool --chip esp32c5 --port <PORT> --before default-reset --after watchdog-reset write-flash `
  --flash-mode dio --flash-size 8MB --flash-freq 80m `
  0x2000 firmware-zigbee/build/zb0/bootloader/bootloader.bin `
  0x8000 firmware-zigbee/build/zb0/partition_table/partition-table.bin `
  0xf000 firmware-zigbee/build/zb0/ota_data_initial.bin `
  0x20000 firmware-zigbee/build/zb0/zb_env_sensor.bin

# ESPHome（单合并镜像，从 0x0）
esptool --chip esp32c5 --port <PORT> --baud 460800 --before default-reset --after watchdog-reset write-flash `
  --flash-mode dio --flash-size 8MB --flash-freq 80m `
  0x0 firmware-esphome/variants/.esphome/build/esp0-baseline/build/firmware.factory.bin
```

## 致谢

本项目适配（非大段照搬）自：

- **[esp-zigbee-sdk](https://github.com/espressif/esp-zigbee-sdk)** 的
  `examples/sleepy_devices/light_sleep_end_device` —— ZB1 的低功耗 `sdkconfig` 取自该例程：
  `CONFIG_PM_ENABLE`、tickless idle、`CONFIG_IEEE802154_SLEEP_ENABLE`（802.15.4 掉电）、
  `rx_on_when_idle=false`、`FREERTOS_HZ=1000`、CPU 固定 160/160 MHz 无 DFS（例程的
  `esp_pm_config_t {max_freq_mhz=min_freq_mhz=160, light_sleep_enable=true}` 写法）。
- **[Bosch BME68x Sensor API](https://github.com/boschsensortec/BME68x_SensorAPI)**
  （BSD-3-Clause）—— vendored 在 `firmware-zigbee/components/bme680/vendor/`。
- **[ESPHome](https://esphome.io/)** —— WiFi 变体的构建框架。

完整引用与许可说明见 [`ATTRIBUTION.md`](ATTRIBUTION.md)。

## 许可证

本仓库采用 **MIT License** —— 见 [`LICENSE`](LICENSE)。第三方组件保留各自许可
（Bosch 驱动为 BSD-3-Clause、esp-zigbee-lib 为 Apache-2.0 等），见
[`ATTRIBUTION.md`](ATTRIBUTION.md)。