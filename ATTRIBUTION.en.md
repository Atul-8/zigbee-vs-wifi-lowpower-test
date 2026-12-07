# Attribution and Third-Party Code

This repository (MIT License) references the projects below during development and
integrates some third-party code. Each source, its license, and usage are listed.

## 1. Integrated third-party code

| Code | Location | License | Origin |
| --- | --- | --- | --- |
| Bosch BME68x SensorAPI | `firmware-zigbee/components/bme680/vendor/` | BSD-3-Clause | Bosch Sensortec GmbH |
| esp-zigbee-lib (Espressif Zigbee stack) | `firmware-zigbee/managed_components/espressif__esp-zigbee-lib/` | Apache-2.0 | Espressif |

> `firmware-zigbee/components/bme680/bme680.c` is an ESP-IDF adapter over the Bosch
> SensorAPI (MIT, this repo), but it depends on the `vendor/` drop (BSD-3-Clause); keep
> its LICENSE when distributing.

## 2. Referenced projects (configuration/ideas reused, code not copied wholesale)

| Project | What was reused | License |
| --- | --- | --- |
| esp-zigbee-sdk `light_sleep_end_device` example | ZB1 low-power `sdkconfig`: `PM_ENABLE`, tickless idle, `IEEE802154_SLEEP_ENABLE` (802.15.4 power-down), `rx_on_when_idle=false`, `FREERTOS_HZ=1000`, CPU 160/160 MHz with no DFS | CC0 / example |
| DerekSeaman/ESPHome-Seeed-Xiao-ESP32-c5-Config | XIAO ESP32-C5 board-level sdkconfig (8MB flash / dual-band / Wi-Fi 6) | see that repo |

## 3. Build / test tools (not linked into firmware)

| Tool | Purpose | License |
| --- | --- | --- |
| ESPHome | build framework for the three ESPHome variants | GPL-3.0 (build tool only) |
| aioesphomeapi | ESPHome native-API subscribe/verify tool | MIT |
| ESP-IDF | Zigbee firmware build framework | Apache-2.0 |

## 4. Notes

- This repository's own code is MIT; see the root `LICENSE`.
- Third-party license texts are kept in each component's `LICENSE` file.
- If an upstream project is not vendored with its license file, restore the matching
  LICENSE before distribution.