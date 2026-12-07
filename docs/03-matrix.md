# 03 · 实验矩阵与构建变体

> **状态**：变体定义与差异表是**契约**。`experiment.yaml` + `tools/gen_configs.py` + `tools/check_parity.py` **已落地**（生成物：`firmware-zigbee/main/experiment_config.h`、`firmware-esphome/packages/experiment.generated.yaml`、`generated/parity.json`）；两个固件仓也已有实体：`firmware-esphome/variants/*.yaml` **已通过 ESPHome 2026.11.2 `esphome config`**，`firmware-zigbee/` 有源码与 `build.ps1` 但**尚未编译**。因此下文的 sdkconfig 片段仍**未经 `idf.py build` 验证**，YAML 片段已通过 `esphome config`（静态）。
> 表的**契约值**（要达到的寄存器/行为效果）不可改；键名以落地时的 ESP-IDF v6.1.x / ESPHome 2026.11 语法为准。

---

## 1. 五个变体

| 格 | 仓库 | 变体名 | 一句话定义 | 进主表 |
| --- | --- | --- | --- | --- |
| **ZB0** | `firmware-zigbee` | `zb0` | Zigbee ED，射频常开，PM 关闭，poll 3000 ms，日志/console 关闭 | ✅ |
| **ZB1** | `firmware-zigbee` | `zb1` | Zigbee sleepy ED：`rx_on_when_idle=false`（`esp_zb_start()` 之前）+ PM light sleep，poll 5000 ms | ✅ |
| **ESP0** | `firmware-esphome` | `esp0` | ESPHome，`power_save_mode: none`，无 power management | ✅ |
| **ESP1** | `firmware-esphome` | `esp1` | ESPHome，`power_save_mode: light` + `platform: esp32_power_management`（自动 light sleep） | ✅ |
| **ESP1b** | `firmware-esphome` | `esp1b` | ESPHome + `deep_sleep`（`run_duration: 10s` / `sleep_duration: 50s`），**不叠加 light sleep** | ❌ pilot |

**变体命名规则**：`<variant>` 直接用作目录名与元数据 `variant` 字段，例如 `runs/2026-12-08-zb1-r1/`。

## 2. 关键配置差异

### 2.1 Zigbee 侧（sdkconfig）

以 `firmware-zigbee/sdkconfig.defaults` 为基线，变体差异放在 **`firmware-zigbee/sdkconfig.defaults.zb0` / `sdkconfig.defaults.zb1`**（`tools/check_parity.py` 按这两个文件名发现变体）；不存在的文件会被报 `PENDING` 而不是静默跳过。

| 配置项 | ZB0 | ZB1 | 说明 |
| --- | --- | --- | --- |
| `CONFIG_IDF_TARGET` | `esp32c5` | `esp32c5` | 相同 |
| `CONFIG_ZB_ENABLED` | `y` | `y` | 相同 |
| `CONFIG_ZB_ZED` | `y` | `y` | 相同（ED 角色） |
| `CONFIG_ZB_SDK_1xx` | `y` | `y` | 相同；仅影响头文件搜索路径，不改变链接库 |
| `CONFIG_PM_ENABLE` | **`n`** | **`y`** | ZB0 显式关闭；这是基线定义的一部分 |
| `CONFIG_FREERTOS_USE_TICKLESS_IDLE` | **`n`** | **`y`** | 与 PM 同开同关 |
| `CONFIG_LOG_DEFAULT_LEVEL_NONE` | **`y`** | **`y`** | 计量构建统一关日志（N-10） |
| `CONFIG_ESP_CONSOLE_NONE` | **`y`** | **`y`** | 关 console（含 USJ 控制台） |
| `CONFIG_ESPTOOLPY_FLASHSIZE_8MB` | `y` | `y` | 与模组实际容量一致；`partitions.csv` 也按 8 MB 排布（注释明写 "8 MB flash"） |
| 运行时：`rx_on_when_idle` | 保持默认 `true` | `esp_zb_set_rx_on_when_idle(false)`，**必须在 `esp_zb_start()` 之前** | 入网后再改无效（[04-reference-audit.md](04-reference-audit.md) R-08） |
| 运行时：`keep_alive` | 3000 ms | 5000 ms | `esp_zb_cfg_t.nwk_cfg.zed_cfg.keep_alive` |
| 运行时：`esp_pm_configure` | 不调用（CPU 160 MHz 固定：`CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160`） | `{max_freq_mhz=160, min_freq_mhz=40, light_sleep_enable=true}`，在 `esp_zb_start()` 之前 | 802.15.4 在驱动初始化时注册 light-sleep hook；DFS + light sleep 属同一策略因子 |
| 上报寻址 | 显式 `0x0000`/EP1 | 同左 | 不依赖绑定表（R-09） |
| 上报触发方式 | 每样本**手动发 4 条独立 report**（T/RH/P/gas 各一条），**固件不配置 ZCL Configure Reporting** | 每 60 s 推送 4 个实体 | ZHA 仍可能下发 Configure Reporting 带来**额外**上报：窗口内要统计实际上报条数并记录（会抬高 ZB 侧事件数与功耗） |

**构建命令形状**（，见 [05-runbook.md](05-runbook.md) §3）：

```powershell
idf.py -B build\zb1 `
  -D SDKCONFIG=build\zb1\sdkconfig `
  -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.zb1" `
  build
```

### 2.2 ESPHome 侧（YAML：生成包 + 变体）

**分层（容易写错的地方）**：BME680 与 I2C **只允许出现在生成包里**，变体文件只放电源策略。

```
experiment.yaml
  └─ tools/gen_configs.py
       ├─ firmware-esphome/packages/experiment.generated.yaml   # substitutions + i2c + 唯一 bme680（4 实体）
       └─ firmware-zigbee/main/experiment_config.h              # EXPERIMENT_* 宏

firmware-esphome/
  ├─ packages/experiment.generated.yaml   # AUTO-GENERATED，勿手改
  ├─ common/base.yaml                     # board / api / wifi 公共头
  ├─ scripts/check_variants.py            # 不需要 ESPHome 的静态校验（受控变量 + 禁止项）
  └─ variants/
       ├─ esp0-baseline.yaml              # ESP0
       ├─ esp1-light-sleep.yaml           # ESP1
       ├─ esp1b-deep-sleep.yaml           # ESP1b（pilot）
       └─ debug-usb-logs.yaml             # 排障用，带 console+日志，功耗数值作废
       # 只放 wifi.power_save_mode / power_management / deep_sleep
       # 必须 !include 生成包；不得自带 sensor / i2c / logger
```

**真实命令**（`.venv` 在 `firmware-esphome/` 下）：

```powershell
cd firmware-esphome
python scripts\check_variants.py
.\.venv\Scripts\esphome.exe config variants\esp1-light-sleep.yaml
```

Zigbee 侧构建入口是 `firmware-zigbee/build.ps1 -Variant zb1`（变体只通过 `sdkconfig.defaults.zb1` 片段表达，源码共享）。

| 配置 | ESP0 | ESP1 | ESP1b |
| --- | --- | --- | --- |
| `wifi.power_save_mode` | **`none`** | **`light`** | **`none`** |
| `power_management` | 无（连 `power_management:` 键都不出现） | `- platform: esp32_power_management` + `enable_light_sleep: true` + `min_frequency: 40MHz` + `max_frequency: 160MHz` | 无 |
| `deep_sleep` | 无 | 无 | `run_duration: 10s`、`sleep_duration: 50s` |
| BME680 / i2c / 采样 60 s / 4 实体 | 来自生成包（三格相同） | 同左 | 同左 |
| `logger` | **完全省略该组件**（配置里不出现 `logger:` 块，不是 `level: NONE`） | 同左 | 同左 |
| `ota`、`web_server` | 关闭（变体出现即校验失败） | 同左 | 同左 |

**禁止清单（`check_parity.py` 直接 FAIL）**：

| 禁止 | 原因 |
| --- | --- |
| 变体里出现 `logger:` / `web_server:` / `ota:` | 会改变功耗与攻击面；日志关闭只能有一处权威来源 |
| 变体里定义 `sensor:` 或出现 `bme680` | BME680 只允许有一份（生成包），否则两栈参数无从对齐 |
| 旧式顶层 `esp32_power_management:` 键 | ESPHome 2026.11 要求 `power_management: - platform: esp32_power_management` |
| ESP0 出现任何 power management | 基线定义（PM 关闭） |
| ESP1b 同时 `enable_light_sleep: true` | deep sleep 与 light sleep 叠加，能量结构不可解释 |
| 生成物与 `experiment.yaml` 漂移 | `gen_configs.py --check` 失败即拒 |

**待核项（必须回填本文，其中第 1 条是 P0）**：

1. **日志关闭的落地方式（已由 `esphome config` 验证，sdkconfig 层待编译复核）**：契约是**完全不生成 `logger` 组件**（`logger: none` 的语义 = 配置里没有 `logger:` 块），而不是 `logger: {level: NONE, baud_rate: 0}`——后者仍会初始化 UART/USJ 输出通路，`level: NONE` 只压级别、不关驱动。
   **现状**：已用 ESPHome 2026.11.2 `esphome config` 展开四个配置，**展开结果中均无 `logger` 组件**（原先"ESPHome 可能默认注入 logger"的担心不成立）。
   **剩余待办**：① Zigbee 侧 `CONFIG_LOG_DEFAULT_LEVEL_NONE` / `CONFIG_ESP_CONSOLE_NONE` 只能在 `idf.py build` 后从 `sdkconfig` 复核；② ESPHome 侧"config 展开无 logger"不等于"运行期不注册 USJ 驱动"，仍以 V3（USB 全程断开）+ 波形 `<1 mA` 占比作为生效证据。
2. `oversampling: 8X / 4X / 4X` 与 `iir_filter: 3X` 的键名已被 ESPHome 2026.11.2 `esphome config` **接受**（四配置通过，键名写错会直接报错）。剩余：把展开值与契约逐项对照（`check_parity.py` 已做静态比对）+ 上电后**寄存器回读**确认实际写入值。
3. `platform: esp32_power_management` 已通过 `esphome config`（**配置层**合法，`min_frequency: 40MHz`/`max_frequency: 160MHz` 被接受）。仍未验证的是**运行期**是否真的进入 light sleep：只能靠 V2（≤0.5× 基线）+ `<1 mA` 占比 > 50% 判定。若运行期不生效，ESP1 实际只是 `power_save_mode: light`（modem sleep），结果里必须改标签，不得称 light sleep（[04-reference-audit.md](04-reference-audit.md) R-01/R-02）。
4. ESP1b 的 `run_duration: 10s` 是否够走完 boot → 关联 → DHCP → 采样 → 上报。**若不够**，pilot 测到的只是"深睡 + 没上报"，需把 `run_duration` 加到 20–25 s 并重跑（改 `experiment.yaml` → 全套重跑规则见 [00-protocol.md](00-protocol.md) §11；pilot 单独重跑即可，因为它不进主表）。
5. `fast_connect` / `manual_ip` / `api` 未写入 `experiment.yaml`，需决定并在元数据记录（影响 ESP1b 的唤醒成本）。

### 2.3 两栈"必须逐项相同"的清单

| 项 | 值 | 机器校验 |
| --- | --- | --- |
| 采样周期 | 60 s | ✅ `check_parity`（头文件宏 = 生成包 substitution = yaml） |
| 上报周期 | 60 s | ✅ `check_parity` |
| 上报值数 | 4（实体名 `exp_*`） | ✅ `check_parity`（检查 4 个实体块与名字） |
| heater | 320 °C / 150 ms，每次采样 | ✅ `check_parity` + `gas_interval == sample_interval` 专项检查 |
| IIR | 3 | ✅ `check_parity` |
| 过采样 | 8x/4x/4x | ✅ `check_parity` |
| 预热丢弃 | 3 样本 | ✅ `check_parity`（含"必须 = 3"的硬断言） |
| I2C | GPIO10/9，100 kHz，0x76 | ✅ `check_parity` |
| CPU 频率边界 | 基线 160 MHz 固定（`sdkconfig.defaults` / `base.yaml`）；低功耗格 40–160 MHz | ✅ `check_parity` 双向校验：ZB 源码 `ZB_CPU_MAX_MHZ`/`ZB_CPU_MIN_MHZ_LOW_POWER` + `CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ`；ESP `cpu_frequency` + ESP1 `min/max_frequency` |
| ED poll（ZB0 3000 / ZB1 5000 ms） | — | ✅ `check_parity`：扫描 `firmware-zigbee/main` 的 keep_alive 常量并与 `variants.*.keep_alive_ms` 比对 |
| Zigbee 信道 15 / AP 信道 1 / 20 MHz / DTIM 1 | — | ⚠️ `check_parity` 只校验这些值在 `experiment.yaml` 里存在且自洽；协调器与路由器上的**实际设置**仍靠现场核对（CV-16/17） |

## 3. 预期功耗机制（先写预测，再看数据）

写下预测是为了**防止事后编故事**：拿到数据后若与预测不符，要解释"为什么机制判断错了"，而不是改预测。

| 格 | 预期量级 | 主导机制 | 可证伪的观察 |
| --- | --- | --- | --- |
| **ZB0** | 数十 mA | MCU 160 MHz 常开 + radio 常开 + 每 3 s poll | 平均电流随 poll 周期近似线性；<1 mA 占比 ≈ 0 |
| **ZB1** | 亚 mA – 数 mA | light sleep + DFS（40–160 MHz）为主；残余 = poll（5 s）+ 每次上报 TX + 每 60 s 的 BME680 加热 | <1 mA 占比 > 50%；poll 改 30 s 后平均电流下降 |
| **ESP0** | 数十 mA | MCU 常开 + Wi-Fi 常收（`power_save_mode: none`， radio 常开） | 与 ZB0 同量级；差异主要来自射频占空比与帧长 |
| **ESP1** | 亚 mA – 数 mA | modem sleep + auto light sleep + DFS（40–160 MHz）；残余 = DTIM 唤醒（102.4 ms × 1）+ 每次上报 | <1 mA 占比 > 50%；DTIM1→DTIM3 后电流明显下降（官方同口径 1.342 mA → 0.651 mA 量级） |
| **ESP1b** | pilot，看"每报告能量" | 每次唤醒（`run_duration: 10s`）：boot + 关联 + DHCP + 采样 + 上报，其余 50 s 为深睡（板级 15 µA 级） | 每报告能量随 `run_duration` 缩短而非线性下降；唤醒次数 × 固定成本 ≫ 深睡电流 |

**预警**：若 ZB1 或 ESP1 的 <1 mA 占比 < 20%，说明"睡眠"没进去。三个最常见原因：① USB 数据线还在（USJ 锁）；② `rx_on_when_idle` 在 `esp_zb_start()` 之后才设置；③ `power_management: - platform: esp32_power_management` 没生效（框架/板型不支持）。按 [05-runbook.md](05-runbook.md) §6 排障，**不要先怀疑表计**。

## 4. 运行顺序（10 次）

| # | 格 | 重复 | run_id 示例 |
| --- | --- | --- | --- |
| 1 | ZB0 | r1 | `2026-12-08-zb0-r1` |
| 2 | ESP0 | r1 | `2026-12-08-esp0-r1` |
| 3 | ZB1 | r1 | `2026-12-08-zb1-r1` |
| 4 | ESP1 | r1 | `2026-12-08-esp1-r1` |
| 5 | ESP1b | r1 | `2026-12-08-esp1b-r1` |
| 6 | ESP1b | r2 | `2026-12-08-esp1b-r2` |
| 7 | ESP1 | r2 | `2026-12-08-esp1-r2` |
| 8 | ZB1 | r2 | `2026-12-08-zb1-r2` |
| 9 | ESP0 | r2 | `2026-12-08-esp0-r2` |
| 10 | ZB0 | r2 | `2026-12-08-zb0-r2` |

序列是回文，每对比较满足 ABBA（推导见 [00-protocol.md](00-protocol.md) §5）。**不要重排**：重排等于放弃时间漂移平衡。

## 5. 每格前置检查（打印出来逐项打勾）

**A. 环境与基础设施（每格都查，10 秒）**

- [ ] AP 2.4 GHz：信道 **1**、带宽 **20 MHz**、DTIM **1**（值已定稿并补入 `experiment.yaml`，见 [00-protocol.md](00-protocol.md) §3.1 G-02）
- [ ] 协调器信道 = **15**（`experiment.yaml environment.zigbee_channel`），允许入网窗口已打开
- [ ] 现场温湿度在 **25 ± 3 °C** / 40–60 %RH；无风、无直射光、无人靠近
- [ ] 直流源 3.8 V / 限流 200 mA，输出**关闭**待接

**B. 构建与烧录（每格都查，防烧错变体）**

- [ ] 变体名 = 本格（`zb0`/`zb1`/`esp0`/`esp1`/`esp1b`）
- [ ] `git -C firmware-zigbee rev-parse HEAD` 或 `git -C firmware-esphome rev-parse HEAD` 已记入 `meta.json`
- [ ] 烧录前 `idf.py size` / `esphome config` 输出的配置哈希已存档
- [ ] 计量构建是 **silent**（日志/console 关闭）

**C. 数据通路（拔 USB 之前必须全绿）**

- [ ] 入网成功（Zigbee：ZHA 出现设备；ESPHome：API `connected`）
- [ ] **连续 3 条上报**（对应预热 3 样本），时间戳间隔 60 s ± 2 s
- [ ] 4 个值都有（T/RH/P/gas，gas 非 0）
- [ ] 掉线/重连计数 = 0

**D. 计量切换（拔 USB 之后）**

- [ ] USB 数据线已拔出（目视确认，含 OTG 转接）
- [ ] 表计串在 BAT+ 高侧，GND 单点
- [ ] 表计已开始记录，支路电流 > 0.1 mA（V3）
- [ ] 仍在出数（再等 1 个周期确认）

## 6. 需要记录的元数据字段

每格一个 `runs/<run_id>/meta.json`，字段固定（分析脚本按此读）：

| 字段 | 类型 | 示例 | 来源 |
| --- | --- | --- | --- |
| `run_id` | string | `2026-12-08-zb1-r1` | 目录名 |
| `variant` | enum | `zb1` | 本格 |
| `rep` | int | `1` | 重复序号 |
| `seq` | int | `3` | §4 的序号（用于顺序分析） |
| `started_at` / `ended_at` | ISO8601 | `2026-12-08T14:02:11+08:00` | 运行者 |
| `fw_repo` / `fw_commit` | string | `firmware-zigbee` / `d18b2bb` | `git rev-parse` |
| `config_hash` | string | `sha256:…` | 构建脚本输出 |
| `idf_version` / `esphome_version` | string | `v6.1.1` / `2026.11.2` | 工具链 |
| `meter` | enum | `ppk2` / `ina228` / `iotpower_cc` | 运行者 |
| `meter_sr_hz` | number | `100000` | 表计配置 |
| `meter_noise_ua` | number | `1.5` | 噪声底标定 |
| `v_bat` | number | `3.80` | 万用表/源读数 |
| `i_limit_ma` | number | `200` | 源限流 |
| `ap_ssid` / `ap_channel` / `ap_bw_mhz` / `dtim` | mixed | `lab-2g` / `1` / `20` / `1` | AP 后台 |
| `zb_channel` | int | `25` | ZHA |
| `zb_parent` | string | `0x0000` | 邻居表 |
| `poll_ms` | int | `5000`（ZB1）/ `3000`（ZB0） | 固件常量 |
| `env_start` / `env_end` | `{t_c, rh}` | `{23.1, 45}` | 现场温湿度计 |
| `warmup_s` / `window_s` | int | `180` / `600` | 契约 N-06/N-07 |
| `usb_off_at` | ISO8601 | `2026-12-08T14:11:40+08:00` | 运行者 |
| `reboot_during_run` | bool | `false` | V6 判定 |
| `deps` | array | `[]` | 追溯 |

`meta.json` 与 `samples.csv`、`samples.ingest.json`、`reports/` 同目录，一起归档（见 [06-analysis.md](06-analysis.md) §7）。

## 7. 与其它文档的关系

- 变体定义的"为什么"：[00-protocol.md](00-protocol.md) §4
- 每个配置项的追踪与披露：[02-controlled-variables.md](02-controlled-variables.md)
- 具体怎么烧、怎么采：[05-runbook.md](05-runbook.md)
- 空结果表：[08-results-template.md](08-results-template.md)