# 参考与第三方代码声明（ATTRIBUTION）

本仓库（MIT License）在开发过程中参考了以下项目，并集成了部分第三方代码。各来源的许可证与用途列明如下。

## 一、集成的第三方代码

| 代码 | 位置 | 许可证 | 来源 |
| --- | --- | --- | --- |
| Bosch BME68x SensorAPI | `firmware-zigbee/components/bme680/vendor/` | BSD-3-Clause | Bosch Sensortec GmbH |
| esp-zigbee-lib（Espressif Zigbee 库） | `firmware-zigbee/managed_components/espressif__esp-zigbee-lib/` | Apache-2.0 | Espressif |

> `firmware-zigbee/components/bme680/bme680.c` 是对 Bosch SensorAPI 的适配层，本身 MIT，但依赖 BST 的 `vendor/`（BSD-3-Clause），分发时须保留其 LICENSE。

## 二、参考方案（仅借鉴配置/思路，未直接复制代码）

| 项目 | 用途（具体借用了什么） | 许可证 |
| --- | --- | --- |
| esp-zigbee-sdk `light_sleep_end_device` 例程 | ZB1 低功耗 sdkconfig：`PM_ENABLE`、tickless idle、`IEEE802154_SLEEP_ENABLE`（802.15.4 掉电）、`rx_on_when_idle=false`、`FREERTOS_HZ=1000`、CPU 160/160 无 DFS | CC0 / 示例 |
| DerekSeaman/ESPHome-Seeed-Xiao-ESP32-c5-Config | XIAO ESP32-C5 板级 sdkconfig（8MB flash / 双频 / Wi-Fi 6）参照 | 见该仓库 |

## 三、构建/测试工具（不链接进固件）

| 工具 | 用途 | 许可证 |
| --- | --- | --- |
| ESPHome | ESPHome 三个变体的构建框架 | GPL-3.0（仅作为构建工具使用） |
| aioesphomeapi | ESPHome 原生 API 订阅/验证工具 | MIT |
| ESP-IDF | Zigbee 固件构建框架 | Apache-2.0 |

## 四、说明

- 本仓库自身代码为 MIT License，见根目录 `LICENSE`。
- 第三方代码的完整许可文本保留在各组件目录的 `LICENSE` 文件中。
- 若上游项目未在仓库内保留许可证文件，分发前应回补对应 LICENSE。