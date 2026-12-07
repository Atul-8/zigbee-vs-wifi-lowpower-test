# firmware-esphome — Zigbee vs ESPHome 功耗对比（ESPHome 侧固件）

ESP32-C5（Seeed XIAO ESP32-C5）+ Grove BME680 的 ESPHome 配置集合，用于与
`firmware-zigbee` 的同名变体做「常供电基线 vs 低功耗」功耗对比。

本仓库**只放 ESPHome 配置**；BME680 采样参数不在这里定义 —— 它们来自
umbrella 仓库 `experiment.yaml` 经 `tools/gen_configs.py` 生成的
`packages/experiment.generated.yaml`（单一事实源，自动生成，勿手改）。

- 目标版本：**ESPHome 2026.11.2**（本机实测，`esphome version` → `Version: 2026.11.2`）
- 板级：`board: seeed_xiao_esp32c5`、`framework: esp-idf`、`flash_size: 8MB`、`cpu_frequency: 160MHz`
  （Seeed 规格页写明 XIAO ESP32-C5 为 8MB PSRAM + 8MB Flash）

---

## 1. 变体表

| 变体 | 文件 | 进主表 | Wi-Fi 省电 | CPU 功耗管理 | 深睡 | logger / web_server / ota | 用途 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **ESP0** | `variants/esp0-baseline.yaml` | ✅ | `power_save_mode: none` | 无 | 无 | 全无 | 常供电基线 |
| **ESP1** | `variants/esp1-light-sleep.yaml` | ✅ | `power_save_mode: light` | `power_management` / `platform: esp32_power_management`：`enable_light_sleep: true`、`min_frequency: 40MHz`、`max_frequency: 160MHz` | 无 | 全无 | 低功耗（Wi-Fi light sleep + DFS） |
| **ESP1b** | `variants/esp1b-deep-sleep.yaml` | ❌ pilot | `power_save_mode: none` | 无 | `run_duration: 10s` + `sleep_duration: 50s` | 全无 | 只回答「60s 级上报下 deep sleep 是否更差」，不作主结论 |
| debug | `variants/debug-usb-logs.yaml` | ❌ | `power_save_mode: none` | 无 | 无 | 仅开 logger（USB Serial/JTAG） | 接线/供电/I2C 排障，**不可用于计量** |

三者共用同一份 `packages/experiment.generated.yaml`（i2c + 单个 bme680 平台，
60s 采样/上报、OS 8X/4X/4X、iir_filter 3X、heater 320°C/150ms、address 0x76、
SDA GPIO10 / SCL GPIO9 / 100kHz）。三个计量变体除「功耗策略」与 ESP1b 的
`deep_sleep` 外不得有差异 —— 该约束由 `scripts/check_variants.py` 逐条断言。

---

## 2. 目录结构

```
firmware-esphome/
├── common/base.yaml                     # esphome / esp32 / wifi / api 公共段
├── packages/experiment.generated.yaml   # 生成物（i2c + bme680，勿手改）
├── variants/
│   ├── esp0-baseline.yaml
│   ├── esp1-light-sleep.yaml
│   ├── esp1b-deep-sleep.yaml
│   └── debug-usb-logs.yaml
├── secrets.example.yaml                 # ssid / password / api key 占位
├── validate.ps1                         # 一键校验（静态断言 + esphome config）
├── scripts/check_variants.py            # 受控变量断言（不依赖 ESPHome）
└── README.md
```

`common/base.yaml` 被各变体通过 `packages:` 引入；变体文件优先级高于包文件。

---

## 3. 快速开始（USB 烧录）

```powershell
# 1) Python 环境（只装 Python 包；ESP-IDF 工具链由 esphome compile 首次运行时下载）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install esphome

# 2) 凭据：把 secrets.example.yaml 复制成 variants\secrets.yaml 并填真实值
#    为什么放在 variants\ 见第 6 节「secrets 位置」
Copy-Item secrets.example.yaml variants\secrets.yaml
notepad variants\secrets.yaml

# 3) 校验（建议每次改配置都跑）
.\validate.ps1

# 4) USB 烧录（板子插 USB-C，第一次必须用 USB）
.\.venv\Scripts\esphome.exe run variants\esp0-baseline.yaml
.\.venv\Scripts\esphome.exe run variants\esp1-light-sleep.yaml
.\.venv\Scripts\esphome.exe run variants\esp1b-deep-sleep.yaml
.\.venv\Scripts\esphome.exe run variants\debug-usb-logs.yaml     # 排障用
```

> **没有 OTA**：三个计量变体都没有 `ota:` 组件，改配置只能再插 USB 重烧。
> 这是刻意的 —— OTA 组件常驻监听、占内存、并在启动早期参与网络初始化，会污染
> 两变体的功耗对比，也要求固件在窗口期内保持固定。

烧录后如果 `esphome run` 找不到串口：XIAO 的 USB 是原生 USB Serial/JTAG，
按住 BOOT 再插线可进下载模式；烧完拔插一次复位。

---

## 4. 校验结果（本机实测，2026-12-07）

环境：Windows + Python 3.12.10 + ESPHome 2026.11.2（venv 内），ESP-IDF 工具链**未安装**。

```
> .\validate.ps1
[0] esphome 版本：Version: 2026.11.2
[1] 复用已有 ...\variants\secrets.yaml
[2] 静态受控变量检查（scripts/check_variants.py）...
[3] esphome config variants\esp0-baseline.yaml ...
    OK: variants\esp0-baseline.yaml
[3] esphome config variants\esp1-light-sleep.yaml ...
    OK: variants\esp1-light-sleep.yaml
[3] esphome config variants\esp1b-deep-sleep.yaml ...
    OK: variants\esp1b-deep-sleep.yaml
[3] esphome config variants\debug-usb-logs.yaml ...
    OK: variants\debug-usb-logs.yaml
[4] 跳过 esphome compile（未加 -Compile；且本机未安装 ESP-IDF 工具链）

全部校验通过。
```

`scripts/check_variants.py` 输出：

```
[1] 生成包 packages/experiment.generated.yaml 契约
[2] 变体 esp0 / esp1 / esp1b / debug
[3] 变体间差异审计
     ESP0 vs ESP1 差异路径：esphome.friendly_name, esphome.name, power_management, wifi.power_save_mode
     ESP0 vs ESP1b 差异路径：deep_sleep, esphome.friendly_name, esphome.name
[4] 源文本扫描：web_server / ota / logger / sensor 只出现在允许的位置

结果：136/136 通过，0 失败
PASS: 全部受控变量断言通过
```

- `esphome.name` / `esphome.friendly_name` 是设备身份（HA 里区分三台），不属于受控变量，已在断言里单独豁免。
- `esphome config` 解析后的关键值（四变体一致）：`i2c.sda: 10`(GPIO10)、`i2c.scl: 9`(GPIO9)、
  `frequency: 100000.0`、`address: 0x76`、`iir_filter: 3X`、`update_interval: 60s`、
  `heater: {temperature: 320, duration: 150ms}`、`cpu_frequency: 160MHZ`、`band_mode: 2.4GHZ`。
- 未验证项见第 8 节（**没有**跑过 `esphome compile`，也没上过硬件）。

---

## 5. HA（Home Assistant）接入

1. HA → 设置 → 设备与服务 → 添加集成 → **ESPHome**。
2. 主机填 `esp0-baseline.local`（mDNS）或设备 IP；端口默认 6053。
3. 不加加密（未配置 `api.encryption`），因此不需要粘贴密钥；`api.reboot_timeout: 0s`
   表示 API 连不上也不会自动重启（避免把网络抖动变成重启循环、污染功耗）。
4. 接入后出现 4 个实体：`exp_temperature` / `exp_pressure` / `exp_humidity` /
   `exp_gas_resistance`（`exp_*` 是生成器给的英文 slug，HA 里显示为
   `ESP0 Baseline exp_temperature` 之类；用 `friendly_name` 区分变体）。
5. 上报周期 60s（`update_interval: 60s`，来自生成包）。
6. ESP1b（deep sleep）在 HA 里会周期性 unavailable —— 每次只醒 ~10s，属预期，
   不要用「在线时长」判断它是否工作，用上报条数。

> 若你确实想开 API 加密：在 `common/base.yaml` 的 `api:` 下加
> `encryption: {key: !secret api_encryption_key}`，`api_encryption_key` 必须是
> 32 字节 base64（`secrets.example.yaml` 里有占位）。**三个计量变体必须一起改**，
> 否则两变体的加解密负载不同，实验失效。当前配置统一关闭。

---

## 6. 2026.11 语法要点（都是实测踩出来的）

| 项 | 结论 | 证据 |
| --- | --- | --- |
| `sdkconfig_options` 位置 | **必须写在 `framework:` 下**，写在 `esp32:` 顶层会报 `[sdkconfig_options] is an invalid option for [esp32]` | 2026.11.2 源码 `components/esp32/__init__.py` 中路径为 `[CONF_FRAMEWORK, CONF_SDKCONFIG_OPTIONS]`；实测报错后修正通过 |
| Wi-Fi HE / 5G 选项 | `CONFIG_SOC_WIFI_HE_SUPPORT: "y"`、`CONFIG_ESP_WIFI_11AX_SUPPORT: "y"`、`CONFIG_SOC_WIFI_SUPPORT_5G: "y"` 三项直接写 `"y"` 即被接受 | 四变体 `esphome config` 通过，输出 `framework.sdkconfig_options` 保留原值 |
| `esp32_power_management` | **不是顶层组件**，是 `power_management` 域下的平台：`power_management: - platform: esp32_power_management`。顶层写 `esp32_power_management:` 报 `Component esp32_power_management cannot be loaded via YAML (no CONFIG_SCHEMA)` | 源码 `components/power_management/__init__.py` 有 `IS_PLATFORM_COMPONENT = True`；实测两种写法各跑一次 |
| `band_mode` | 2026.11 **有**该键，取值 `AUTO`/`2.4GHZ`/`5GHZ`，且 `only_on_esp32` + 仅 `VARIANT_ESP32C5` 可用 → 我们可用 `band_mode: 2.4GHz`（解析成 `2.4GHZ`） | 源码 `components/wifi/__init__.py` 的 `CONF_BAND_MODE` 校验；`esphome config` 输出 `band_mode: 2.4GHZ` |
| `secrets.yaml` 位置 | `!secret` 先找「含 `!secret` 的文件所在目录」，失败再回落到「**主配置**所在目录」。我们的 `!secret` 在 `common/base.yaml`、主配置在 `variants/` → secrets 放 `variants/secrets.yaml`；放仓库根目录**无效** | 源码 `yaml_util.py: construct_secret`；实测根目录 version 报 `Error reading file variants/secrets.yaml`，移到 `variants/` 后通过 |
| `logger` 省略 | 不写 `logger:` = 完全没有 logger 组件（不会生成默认 UART 日志），`esphome config` 不报错 | 四变体解析结果中 esp0/esp1/esp1b 无 `logger:` 段 |

---

## 7. USB Serial/JTAG 控制台是否被初始化（计量变体的关键前提）

**结论（配置层）**：三个计量变体不初始化 USB Serial/JTAG 日志控制台。

依据（ESPHome 2026.11.2 源码，逐条可复核）：

1. `components/logger/__init__.py` 里只有 logger 组件在 `hardware_uart: USB_SERIAL_JTAG`
   时才 `add_idf_sdkconfig_option("CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG", True)`。
   计量变体没有 logger 组件 → 该选项永远不会被写入 `y`，保持 ESP-IDF 默认（关闭）。
2. `components/esp32/__init__.py` 的 `esp32.advanced.disable_usb_serial_jtag_secondary`
   **默认 true** → 未启用的情况下写 `CONFIG_ESP_CONSOLE_SECONDARY_NONE=y`，
   即连「secondary console」也不走 USB Serial/JTAG。`esphome config` 输出里能看到
   `disable_usb_serial_jtag_secondary: true`。
3. 只有 `debug-usb-logs` 变体显式 `logger: hardware_uart: USB_SERIAL_JTAG`，它才会打开该控制台。

**在你的机器上复核生成的 sdkconfig（需要工具链）**：

```powershell
.\.venv\Scripts\esphome.exe compile variants\esp0-baseline.yaml   # 首次会下载 ESP-IDF 工具链
Select-String -Path .esphome\build\esp0-baseline\sdkconfig -Pattern 'CONFIG_ESP_CONSOLE'
# 期望：没有 CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y
```

`validate.ps1 -Compile` 会自动做这件事：编译后到 `.esphome/build/<变体>/sdkconfig`
里 grep `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y`，命中即报错。

**本机未执行这一步**（原因见第 8 节）。另外 ESP-IDF 的主控制台默认仍是 UART0
（`CONFIG_ESP_CONSOLE_UART_DEFAULT`），因为没有任何组件向它输出内容，对功耗影响可忽略；
如果你要求连 UART0 控制台也彻底关掉，需要自行加 `CONFIG_ESP_CONSOLE_NONE: "y"`
并在真机上确认启动/panic 不受影响 —— 本仓库没有改，属于未验证项。

---

## 8. deep sleep（ESP1b）注意事项

- `run_duration: 10s` + `sleep_duration: 50s` 只是**名义** 60s 周期；实际周期 =
  `50s + 唤醒耗时 + 醒来后停留的 10s`，其中唤醒耗时包含 ROM 启动、Wi-Fi 关联
  （`fast_connect` 也需要扫描/关联）、DHCP（若未缓存）、API 握手。因此 ESP1b 的
  实际数据点间隔一定 **> 60s**，不能与 ESP0/ESP1 的 60s 直接按点数比，只能按
  「每单位时间能量」比较，并在报告里注明采样点数差异。
- 10s 窗口里能完成「Wi-Fi + API 连接 + 一次 BME680 上报」吗？**没有实测**。
  生成包 `update_interval: 60s` 意味着醒来后不一定立刻有传感器读数（首次读取通常在
  组件 setup 后很快发生，但 BME680 的 gas 加热周期 150ms + 测量时间会叠加）。
  如果实测丢包严重，把 `run_duration` 调到 15s（这是**唯一**允许动的 pilot 参数，
  且必须在实验记录里写明），不要动 `experiment.yaml` 的采样参数。
- deep sleep 期间 API 断开，HA 会显示 unavailable；`api.reboot_timeout: 0s` 避免设备
  因为「连不上 API」在醒着的 10s 里重启。
- deep sleep 会关掉 RTC 之外的几乎所有电源域；GPIO 状态不保留（BME680 会重新初始化）。
- XIAO ESP32-C5 支持 GPIO 唤醒与定时器唤醒；本配置只用定时器。**不要**把 JTAG
  （MTMS/MTDI/MTCK/MTDO）或 D0 用作唤醒源，会丢调试/烧录能力（Seeed 官方提醒）。
- ESP1b 是 pilot：它的结果只用来判断「deep sleep 在这个上报周期下是否明显更差」，
  不进主表、不出主结论。

---

## 9. 受控变量与「差异只允许出现在两处」

`scripts/check_variants.py` 会：
- 解析 `!include` / `!secret` 并做 ESPHome 语义的包合并（dict 深合并、list 拼接、主配置优先）；
- 展开 `${substitution}`（生成包里的 `exp_*` 变量）；
- 断言 ESP0 vs ESP1 的叶子级差异路径 ⊆ {`wifi.power_save_mode`, `power_management`} ∪ {`esphome.name`, `esphome.friendly_name`}；
- 断言 ESP0 vs ESP1b 的差异路径 ⊆ {`deep_sleep`, `esphome.name`, `esphome.friendly_name`}；
- 断言三个计量变体都没有 `logger` / `web_server` / `ota`；
- 断言合并后的 `i2c` 与 `sensor`（BME680）**逐字段等于**生成包，且生成包参数等于契约值
  （GPIO10/GPIO9/100kHz、0x76、60s、8X/4X/4X、3X、320/150ms）；
- 断言 `sensor:` / `i2c:` / `platform: bme680` 只出现在生成包与包文件里，变体文件不重复定义。

注意：这是 ESPHome 合并语义的**近似**实现，权威校验仍是 `esphome config`；两者都跑才算完整。

---

## 10. 风险与未验证项

**未验证（必须真机确认）**

1. **未编译**：本机 `~/.platformio` 只有 Arduino 系 platform，没有 ESP-IDF/pioarduino 工具链；
   Linux 构建机 `ssh idf-vm` 不可达（`ssh: connect to host <idf-vm-ip> port 22: Connection timed out`）。
   因此 `esphome compile` 没有跑，`sdkconfig` 未生成，第 7 节 USB 结论只到源码+默认值层面。
2. **未上硬件**：没有任何真机烧录、串口输出、功耗数据。
3. **测量脚本/表计**不在本仓库（umbrella 的 tools/）。

**风险**

1. **C5 目标较新**：`seeed_xiao_esp32c5` 在 2026.11.2 的 `boards.py` 里存在（variant = `ESP32C5`），
   但 ESP-IDF 侧 C5 支持较新；若首次 `esphome compile` 失败，退路是去掉 board、改用
   `esp32: variant: esp32c5 + flash_size: 8MB` 并重新跑校验（这会改变受控条件，必须记录）。
2. **light sleep + API**：ESP1 的 Wi-Fi light sleep 依赖 AP 的 DTIM/WMM 配置；AP 若把
   DTIM 调得很大，会出现丢包/延迟。实验前确认 AP 是 2.4GHz、DTIM 默认（1~3），并对 ESP0/ESP1
   用同一 AP、同一位置。
3. **light sleep + USB**：ESP1 若插着 USB 并打开串口（USJ 连接），ESPHome 会给
   `CONFIG_USJ_NO_AUTO_LS_ON_CONNECTION=y`，USJ 一连上就**阻止自动 light sleep** → 测出来的
   不是低功耗。所以 ESP1 必须用 BAT 供电、且不能开 debug 变体。这也是 debug 变体不计入实验的原因。
4. **power_down_peripherals 默认 true（C5 属 TOP power domain 变体）**：ESP1 的
   `enable_light_sleep: true` 会带出 `power_down_peripherals: true` 与 `idle_time_before_sleep: 3`
   （该平台默认值，属 light sleep 策略的一部分，`esphome config` 展开可见）。
   该选项作用于芯片内部的 **digital peripheral power domain**（可能包含 I2C 控制器等数字外设；
   ESP-IDF 会在睡眠/唤醒时保存与恢复相关寄存器上下文），**不是**外部 3V3 供电轨断电 ——
   Grove BME680 由 3V3 供电，不在这条供电域内，因此不能由此推断「传感器被冷启动」。
   可验证的处理方式：若实测发现 light sleep 后 BME680 读失败或读数异常，先按「配置偏差」处理 ——
   在 ESP1 的 `power_management` 平台项里显式加 `power_down_peripherals: false`，登记该偏差后
   用同一窗口重跑对比，不要先去怀疑传感器或接线。
5. **deep sleep 重连**：见第 8 节，10s 窗口可能不足以完成关联+DHCP+API 握手，pilot 数据可能
   大面积缺失；缺失就不出结论，不允许用「零上报」记功耗。
6. **接线**：契约用 SDA GPIO10 / SCL GPIO9；XIAO 板载默认 I2C 是 D4/D5（GPIO23/24）。BME680
   必须按契约接 D10(SDA)/D9(SCL)，接错会读不到（排障先用 `debug-usb-logs`）。
7. **8MB flash 与分区**：ESPHome 会按 `flash_size: 8MB` 生成分区表；XIAO ESP32-C5 官方规格
   是 8MB Flash，匹配。若换成其它 C5 模组（4MB），必须改 `flash_size` 并重新校验。

---

## 11. 许可与致谢

- **本仓库的配置与脚本使用 MIT 许可证**，全文见根目录 [`LICENSE`](LICENSE)
  （Copyright (c) 2026 zigbee_vs_esphome contributors）。
- **ESPHome 仅作为工具/平台使用（Apache-2.0），未复制其源码**：ESPHome 以 Python 包形式
  外部安装（`pip install esphome`），本仓库只包含 YAML 配置与本仓库自写脚本；
  Apache-2.0 的许可义务不传染到这些配置，也不需要再分发其源代码。
- `scripts/check_variants.py` 只依赖 PyYAML（MIT）。
- 参考的公开资料（未复制代码）：
  - ESPHome 官方文档：`components/esp32`、`components/wifi`、`components/power_management/esp32_power_management`、
    `components/deep_sleep`、`components/sensor/bme680`
  - Seeed Studio Wiki：XIAO ESP32-C5 Getting Started（规格、引脚、deep sleep 提醒）