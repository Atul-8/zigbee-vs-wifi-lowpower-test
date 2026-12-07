# 00 · 实验协议（Zigbee vs ESPHome 功耗对比）

> **状态**：设计契约（v1，2026-12-07）。**本仓库尚未执行任何一次硬件计量**，本文所有电流/能量数值都是契约或引用值，不是实测结果。
> 机器可读的单一事实源是仓库根 `experiment.yaml`；本文与 `experiment.yaml` 必须逐项一致，冲突时以 `experiment.yaml` 为准并回改本文。

---

## 1. 研究问题

同一块 **Seeed XIAO ESP32-C5 + Grove BME680**、同一套采样/上报契约、同一条 BAT 供电路径，只改**联网协议栈**与**低功耗策略**两个因素，10 min 窗口内的平均电流、每报告能量差多少？

| 编号 | 问题 | 允许的回答形式 |
| --- | --- | --- |
| **RQ1** | 常供电基线（ZB0 vs ESP0）在相同上报契约下，平均电流与每报告能量是否有可分辨差异？ | 区间 + 观测差 + 机制解释 |
| **RQ2** | 低功耗策略（ZB1 vs ESP1）把平均电流压到什么水平？两栈各自的"低功耗"是否真的生效（有数据 + 电流下台阶）？ | 区间 + 有效性判定 + 机制解释 |
| **RQ3** | 同一协议内低功耗相对自身基线的降幅，哪个更大？降幅差异能否用可观测机制（poll/DTIM/重连/睡眠深度）解释？ | 降幅区间 + 机制归因（不排序"哪个协议更好"） |

**不回答**：电池能撑多久、哪个协议"更省电"（跨硬件/跨 AP 不成立）、长期（>1 h）漂移、气体传感器长期稳定性。

## 2. 假设（可证伪）

| 编号 | 假设 | 若观测到 | 证伪条件 |
| --- | --- | --- | --- |
| **H1** | 常供电下两栈平均电流同量级（均 > 10 mA），差异主要来自射频占空比而非 MCU | 两者均 > 10 mA | 任一格 < 5 mA 且数据完整 → H1 错，需查是否已进入睡眠/降频 |
| **H2** | 低功耗格（ZB1/ESP1）能进 mA 以下量级，且显著低于同构建基线（< 50%） | I_avg(ZB1) 与 I_avg(ESP1) 均 ≤ 0.5 × 各自基线 | 任一低功耗格 ≥ 0.5 × 基线 → 该格判"睡眠未生效"（V2 失败），先排障不出结论 |
| **H3** | 低功耗格的"低基座"占主导：窗口内 <1 mA 采样点占比 > 50% | 两格均 > 50% | 占比 < 20% → 波形为持续高电平，机制不是睡眠 |
| **H4** | Zigbee sleepy 的残余功耗主要来自 ED poll（父节点轮询），ESPHome light sleep 的残余主要来自 DTIM 唤醒 | 降 poll 周期或调 DTIM 后电流随之变化 | 两者对 poll/DTIM 不敏感 → 机制归因错，回到波形重新分析 |

假设 H1–H4 都只描述"本装置、本窗口"的可观测行为，不构成对外部世界的断言。

## 3. 数值契约（N-xx）

> 全套 10 次运行共用同一张表；任何一项改动 = 契约升版 + 全套重跑（见 §11）。

| ID | 项 | 值 | 强制方式 | 校验者 |
| --- | --- | --- | --- | --- |
| N-01 | 采样周期 | **60 000 ms**（60 s） | Zigbee：`EXPERIMENT_SAMPLE_INTERVAL_MS=60000`（由 `experiment.yaml` 生成到 `experiment_config.h`）；ESPHome：`update_interval: 60s` | `tools/check_parity.py` |
| N-02 | 上报周期 | **60 000 ms**（60 s，每样本必报） | Zigbee：`EXPERIMENT_REPORT_INTERVAL_MS=60000`，固件**每样本手动发 4 条 report**（不配置 ZCL Configure Reporting）；ESPHome：每 60 s 上报一次全部 4 值 | 同上 + 报告连续性检查 |
| N-03 | 每次上报值数 | **4**：温度、湿度、气压、气体电阻 | 两栈同一采样点产出 4 值 | 同上 |
| N-04 | BME680 过采样/滤波 | forced mode；os_temp **8x**、os_pres **4x**、os_hum **4x**、IIR **3** | 两栈显式写入同一组寄存器值 | 寄存器回读 |
| N-05 | 气体加热 | **320 °C / 150 ms**，**每次采样都点火**（gas 与 T/RH/P 同一采样点） | 两栈同一 heater 配置；gas 周期 = 采样周期 | `check_parity` + 代码审查 |
| N-06 | 预热处理（**两栈不同**） | **Zigbee**：固件丢弃前 **3** 个样本（= 180 s），不上报；**ESPHome**：**无固件级预热**，首条上报在 boot 后约 60 s，前 3 条**真实发出**但落在分析窗口之外 | Zigbee `EXP_WARMUP_SAMPLES` 计数丢弃；两栈统一由分析侧 `--warmup-s 180` 裁剪窗口 | 分析脚本 + 上报时间戳（不对称分析见 [02-controlled-variables.md](02-controlled-variables.md) §2.5） |
| N-07 | 分析窗口 | **600 s**（10 个上报周期） | 分析脚本 `--window-s 600` | `tools/analyze.py` |
| N-08 | 重复与顺序 | 每格 **n=2**；整体 **ABBA 回文**顺序（§5） | runbook 固定的运行序列 | 运行记录表 |
| N-09 | 供电路径 | **3.8 V ± 0.05 V** 经电流表接 **BAT+ / BAT−**，**USB 数据线全程断开** | 接线照片 + 判据 V3（支路电流 > 0.1 mA） | runbook 检查表 |
| N-10 | 日志/控制台 | 计量构建**关闭** console 与 log。Zigbee：`CONFIG_LOG_DEFAULT_LEVEL_NONE=y` + `CONFIG_ESP_CONSOLE_NONE=y`。ESPHome：**完全省略 `logger` 组件**（配置文件里不出现 `logger:` 块）；`logger: {level: NONE, baud_rate: 0}` 只作为无法省略时的 fallback，且必须在偏差表登记 | 构建变体固定 | 配置审查 + `check_parity` |
| N-11 | Zigbee 信道与 poll | 协调器信道固定 **15**（`experiment.yaml environment.zigbee_channel`）；ED poll（`keep_alive`）：ZB0 **3000 ms**、ZB1 **5000 ms**（已写入 `experiment.yaml` 并由 `check_parity` 校验源码常量，见 §3.1 G-01） | 协调器设置 + 固件常量 | runbook 元数据 |
| N-12 | Wi-Fi 环境 | 2.4 GHz、**20 MHz**、**DTIM=1**（`environment.dtim`）；AP 信道固定 **1** 并记录（已写入 `experiment.yaml`，`environment AP/DTIM` 校验通过，见 §3.1 G-02） | AP 后台设置 + 元数据 | runbook 元数据 |
| N-13 | 环境 | **25 ± 3 °C**（`environment.ambient_c: 25`）、40–60 %RH、无风、传感器离板/离人体 ≥ 5 cm | 现场温湿度计 + 摆放标记 | 环境记录表 |
| N-14 | 表计 | ≥ 1 s 采样间隔；优先 PPK2；µA 级判读需 PPK2 或 INA228 | 按 [01-hardware.md](01-hardware.md) §4 选表 | 元数据 `meter` |
| N-15 | 数据完整性 | 600 s 窗口内应有 **10–11** 个采样事件（首尾各算一次），**至少 10 个**；相邻间隔 **≤ 65 s**（60 s ± 5 s）；缺 2 个（<10）即 `VOID`；窗口内 0 次复位 | `python tools\reports_check.py --reports <run>\reports.csv --min-events 10 --max-events 11 --max-interval 65 --cluster-gap 2` | 有效性 V1 |
| N-16 | 有效时长 | 记录 ≥ 600 s；允许累计裁除 ≤ 10 s 表计缺口，裁后 **≥ 590 s** | 分析脚本裁剪日志 | 有效性 V6 |

**换算**：600 s / 60 s = 10 个报告周期；180 s / 3 = 60 s/样本。三个数字必须同时成立，改一个就要改另外两个。

### 3.1 与 `experiment.yaml` 的逐项映射

`experiment.yaml`（schema_version 1）是机器可读的单一事实源，生成物为
`firmware-zigbee/main/experiment_config.h`、`firmware-esphome/packages/experiment.generated.yaml`、`generated/parity.json`。本文与它的对应关系：

| 契约 | `experiment.yaml` 键 | 生成物表现 |
| --- | --- | --- |
| N-01 采样 60 s | `sensor.sample_interval_s: 60` | `EXPERIMENT_SAMPLE_INTERVAL_MS (60000)` / `exp_sample_interval: "60s"` |
| N-02 上报 60 s | `report.interval_s: 60`、`report.on_change: false` | `EXPERIMENT_REPORT_INTERVAL_MS (60000)` / `exp_report_interval` |
| N-03 4 值 | `report.values: [temperature, humidity, pressure, gas_resistance]` | 4 个实体 `exp_temperature` / `exp_pressure` / `exp_humidity` / `exp_gas_resistance` |
| N-04 过采样/IIR | `sensor.oversampling{8,4,4}`、`sensor.iir_filter: 3` | `EXPERIMENT_OS_*`、`EXPERIMENT_IIR_FILTER (3)` / `exp_os_*`、`exp_iir_filter: "3X"` |
| N-05 heater 320/150、每次采样 | `sensor.heater{temperature_c: 320, duration_ms: 150}` | `EXPERIMENT_HEATER_TEMP_C/DUR_MS` / `exp_heater_*` |
| N-06 预热 3 样本 | `sensor.warmup_samples: 3` | Zigbee：`EXPERIMENT_WARMUP_SAMPLES (3)`，**固件里真丢弃**；ESPHome：`exp_warmup_seconds: "180s"` **只是 substitution 参数，生成包里没有 filters/没有丢弃逻辑** |
| N-07 窗口 600 s | `measurement.window_s: 600`、`settle_before_window_s: 180` | `EXPERIMENT_WINDOW_MS (600000)` / `exp_window` |
| N-08 n=2 | `measurement.replicates: 2` | `exp_replicates: "2"` |
| N-09 3.8 V / BAT / 无 USB | `hardware.supply{voltage_v: 3.8, entry: BAT, usb_connected: false}` | —（人工执行项） |
| N-10 关日志 | `variants.*.console/log_level: none`（ZB）、`variants.ESP*.logger: none` | sdkconfig `CONFIG_ESP_CONSOLE_NONE` / `CONFIG_LOG_DEFAULT_LEVEL_NONE`；ESP 侧以**完全不生成 `logger` 组件**落地（`logger: none` 的语义 = 配置里没有 `logger:` 块） |
| N-11 信道 15 | `environment.zigbee_channel: 15` | —（协调器侧设置） |
| N-12 DTIM 1 | `environment.dtim: 1`、`wifi_band: 2.4GHz` | —（AP 侧设置） |
| N-13 25 °C | `environment.ambient_c: 25` | —（环境记录） |
| N-14…N-16 | 无对应键（表计/完整性/有效时长是分析侧契约） | `tools/analyze.py` 参数 |

**补充字段的状态**（原"缺口"，值已定稿，正由 coord 写入 `experiment.yaml`）：

| # | 字段 | 定稿值 | 状态 |
| --- | --- | --- | --- |
| **G-01** | `variants.ZB0/ZB1.keep_alive_ms` | **3000 / 5000 ms** | ✅ 已写入 `experiment.yaml`，并由 `check_parity` 校验源码常量（`zigbee keep_alive constants` = PASS） |
| **G-02** | `environment.ap_channel` / `ap_bw_mhz` | **1 / 20 MHz** | ✅ 已写入 `experiment.yaml`，`check_parity` 的 `environment AP/DTIM` = PASS；AP 侧实际设置仍属现场执行项（CV-16） |
| **G-03** | `measurement.order` 不含 ESP1b pilot | pilot 固定在第 5、6 位 | 设计决定，不补 yaml：pilot 不进主表，其位置按 §5 人工执行 |

## 4. 设计：2×2 + pilot

### 4.1 两个因素、两个水平

| 因素 | 水平 A（基线/常供电） | 水平 B（低功耗） |
| --- | --- | --- |
| **F1 联网协议栈** | Zigbee（802.15.4，ED） | ESPHome（Wi-Fi + 原生 API） |
| **F2 电源策略** | 射频常开、无 PM、无 light sleep、CPU **160 MHz 固定** | Zigbee：`rx_on_when_idle=false`（`esp_zb_start()` 前置）+ PM（light sleep + DFS 40–160 MHz）；ESPHome：`power_save_mode: light` + `power_management: - platform: esp32_power_management` |

### 4.2 四个主格 + 一个 pilot

| 格 | 组合 | 定义 | 是否进 2×2 |
| --- | --- | --- | --- |
| **ZB0** | Zigbee × 基线 | ED，radio 常开，PM 关闭，poll 3000 ms，CPU **160 MHz 固定**（`CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160`） | ✅ |
| **ZB1** | Zigbee × 低功耗 | sleepy ED：`rx_on_when_idle=false` 前置 + PM（light sleep + DFS），poll 5000 ms，CPU 40–160 MHz | ✅ |
| **ESP0** | ESPHome × 基线 | `power_save_mode: none`，无 power management，CPU **160 MHz 固定**（`cpu_frequency: 160MHz`） | ✅ |
| **ESP1** | ESPHome × 低功耗 | `power_save_mode: light` + `platform: esp32_power_management`（自动 light sleep + DFS），CPU 40–160 MHz | ✅ |
| **ESP1b** | ESPHome × deep sleep | 每 60 s 唤醒（run 10 s / sleep 50 s）→ 采样 → 上报 → 深睡；**pilot，只报能量，不进 2×2** | ❌ pilot |

**为什么 ESP1b 单列**：deep sleep 每次唤醒都要重新 boot + 重新关联 AP，能量结构（固定唤醒成本 × 次数）与 light sleep（连续在线、周期性唤醒）不可比。把它塞进 2×2 会把"睡眠架构差异"伪装成"协议差异"。它只回答"ESPHome 侧换 deep sleep 架构大概什么量级"。

**为什么两个因素这样切**：真正决定 µA 级的是"能不能睡"，不是"用哪个协议"。2×2 让"协议效应"在基线行和低功耗行各测一次，从而把"协议效应"与"睡眠效应"分开；只测一条对角线（ZB0 vs ESP1）会把两者混在一起——参考工程正是这样混掉的，见 [04-reference-audit.md](04-reference-audit.md) R-01/R-14。

### 4.3 低功耗格的 PM 设置（两栈同一组边界）

两个低功耗格用**同一组频率边界 40–160 MHz** 并开 light sleep（即"DFS + light sleep"作为一个整体的低功耗策略）：

- Zigbee（ZB1）：`esp_pm_config_t {.max_freq_mhz = 160, .min_freq_mhz = 40, .light_sleep_enable = true}`，且在 `esp_zb_start()` 之前配置（802.15.4 在驱动初始化时注册 light-sleep hook）。
- ESPHome（ESP1，2026.11 平台写法）：

  ```yaml
  power_management:
    - platform: esp32_power_management
      enable_light_sleep: true
      min_frequency: 40MHz
      max_frequency: 160MHz
  ```

**为什么把 DFS 与 light sleep 合成一个因子**：这两个旋钮在真实固件里总是同时出现（开 PM 就同时得到降频与自动 light sleep），把它们拆成"两个变量"会得到 2×2×2 设计，而本实验没有那个样本量（每格 n=2）。所以契约把"低功耗策略"定义为一个复合因子 = **{CPU 40–160 MHz DFS} + {light sleep}**，两栈取**同一组频率边界**，使"协议"仍是唯一被比较的维度。

**因此也不能把低功耗格写成"固定频率 + light sleep"**：那会把 DFS 的节能量排除在"低功耗策略"之外，与 `experiment.yaml` 的变体定义不符，也会低估低功耗格的收益。基线格（ZB0/ESP0）是 **160 MHz 固定、无 PM**（`firmware-zigbee/sdkconfig.defaults` 的 `CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160`、`firmware-esphome/common/base.yaml` 的 `cpu_frequency: 160MHz`），这正是"基线 vs 低功耗"要对比的内容。

**代价（必须披露）**：低功耗格的降幅里同时包含"降频"与"睡眠"两部分，不能整体归给"睡眠深度"。若要拆开，需要额外的频率扫描实验（不在本契约内，见 [07-limitations.md](07-limitations.md) L-01 的同类说明）。

## 5. 运行顺序：ABBA 回文（n=2）

10 次运行按下面的固定顺序执行。序列整体是**回文**（正读反读同一格），因此每一对相邻运行的时间漂移都在两个方向上各出现一次：

> **与 `experiment.yaml` 对齐**：主表 8 次**严格等于** `measurement.order`（ZB0, ESP0, ZB1, ESP1, ESP1, ZB1, ESP0, ZB0）。两个 ESP1b pilot 插在第 5、6 位（即 ESP1-r1 与 ESP1-r2 之间）：既不改动主表相对顺序，又让整体仍是回文（第 k 次与第 11−k 次同格）。

| # | 格 | 重复 | 说明 |
| --- | --- | --- | --- |
| 1 | ZB0 | r1 | 序列开始 |
| 2 | ESP0 | r1 | 交叉插入，避免同协议连测 |
| 3 | ZB1 | r1 | |
| 4 | ESP1 | r1 | |
| 5 | ESP1b | r1 | pilot，夹在 ESP1 之间便于同 wifi 条件对比 |
| 6 | ESP1b | r2 | |
| 7 | ESP1 | r2 | |
| 8 | ZB1 | r2 | |
| 9 | ESP0 | r2 | |
| 10 | ZB0 | r2 | 序列结束 |

逐对验证 ABBA：

- 对 (ZB0, ZB1)：`ZB0(r1) → … → ZB1(r1) → … → ZB1(r2) → … → ZB0(r2)` = **A B B A** ✅
- 对 (ESP0, ESP1)：`ESP0(r1) → … → ESP1(r1) → … → ESP1(r2) → … → ESP0(r2)` = **A B B A** ✅
- 整体回文：第 k 次与第 11−k 次同格 ✅

**允许的例外**：若某次运行作废（§7），补跑必须插在**同格的对称位置**（即替换原位置重跑），不得追加到队尾——追加会破坏回文并重新引入时间偏倚。若无法对称补跑，在偏差记录表登记 `BREAK-PALINDROME` 并在结论中降级为"未平衡顺序，仅供参照"。

**单次运行时长预算**：预热 180 s + 窗口 600 s + 换线/入网 ≈ 15 min/格 → 10 次 ≈ 2.5 h（不含排障）。同一天内完成；跨天必须重新记录环境并视为不同 session。

## 6. 单次运行时间线

标准路径（预热已在 USB 排障阶段自然消耗）：

| 相对时间 | 事件 | 记录项 |
| --- | --- | --- |
| T−∞ | 烧录（USB 在位）、入网/连上 HA、连续 3 条上报确认 | 固件 commit、配置哈希、入网时间 |
| T−180 s | 最后一条 USB 阶段上报；此后不再看串口 | — |
| T−0 | 拔 USB → 接 BAT（经表计）→ 确认仍在出数 | `t_usb_off`、`v_bat` |
| T+0 | 启动表计采集 600 s | `run_id`、`meter`、`sample_rate` |
| T+600 s | 停止采集、导出/规范化、断电 | `samples.csv` + `samples.ingest.json` 路径、事件数 |
| T+610 s | 重启/换下一格 | 偏差记录 |

异常路径（切换电源导致复位）：

| 相对时间 | 事件 |
| --- | --- |
| T+0 | 表计开始记录（总时长 **780 s**） |
| T+0…180 s | 预热段：不参与统计。Zigbee 重启后会重新丢弃 3 个样本（此段无上报）；ESPHome **仍在正常上报**（只是这些数据被分析侧裁掉） |
| T+180…780 s | 分析窗口 600 s |

判定"是否复位"的三个证据：Zigbee 侧是否出现新的 `device_announce`/短地址变化；HA 实体是否 `unavailable` 后恢复；ESPHome 侧 API 日志是否出现 boot 行。任一命中即走异常路径。

## 7. 有效性判据

一次运行只有在 **V1–V6 全部通过**时才进入统计；否则标记作废（`VOID`）并记录原因，**不得**"先记下来再说"。

| 编号 | 判据 | 通过条件 | 不通过的含义 |
| --- | --- | --- | --- |
| **V1** | 数据通路 | 600 s 内 **≥10** 个采样事件（窗口首尾各算一次 → 10–11 个）；相邻间隔 **≤ 65 s**；缺 2 个（<10）即失败 | 数据不通 → 该次电流数字无意义（参考工程 C1 的 18–28 mA 就是这样被误读的） |
| **V2** | 低功耗生效 | 分两层：① **运行级（`analyze.py` 自动）**：基线格 `median(I) > 10 mA`；低功耗格 `median(I) < 5 mA` **且** `p99 > 20 mA`。② **跨格（汇总时人工/脚本比对）**：低功耗格 `I_avg ≤ 0.5 ×` 同构建基线 | 睡眠没进去（USB 在位 / PM 未开 / rx 未关） |
| **V3** | 供电路径 | USB 数据线断开；计量支路电流 > 0.1 mA（证明电流确实过表） | 表在测"充电电流"或"什么都没测" |
| **V4** | 环境稳定 | 窗口内 \|ΔT\| ≤ **1.5 °C**、\|ΔRH\| ≤ **5 %RH** | 环境漂移会以传感器加热/湿度变化的形式进入电流，横向不可比 |
| **V5** | 表计分辨率 | I_avg ≥ **20 ×** 表计噪声底 | 分辨率不够 → 只写"低于 X（上界）"，不给点值 |
| **V6** | 无扰动 | 窗口内 0 次复位、0 次 announce 风暴、0 次 OTA/烧录；数据时长 ≥ 590 s | 复位/重连把均值抬高，必须整段作废 |

**判定顺序**：V3 → V1 → V6 → V4 → V2 → V5。前面失败就不必再算后面。

## 8. 偏差记录表

每个偏离契约或非计划事件都必须登记（写在 [08-results-template.md](08-results-template.md) §5，同步到 `runs/<run_id>/deviations.md`）。空表 = 声称"零偏差"，需签字确认。

| 字段 | 取值示例 | 规则 |
| --- | --- | --- |
| `time` | `2026-12-08T14:32+08:00` | 本地时间，带时区 |
| `run_id` | `2026-12-08-zb1-r1` | 与目录名一致 |
| `kind` | `ENV` / `POWER` / `DATA` / `ORDER` / `METER` / `FW` / `PROC` | 受控词表 |
| `what` | `室温 30 min 内升 2.1 °C` | 现象，含数字 |
| `contract_ref` | `N-13` / `V4` | 违反的契约或判据 |
| `impact` | `I_avg 可能偏高约 0.3 mA（估计）` | 只能是估计，必须标"估计" |
| `action` | `作废重跑` / `保留并标注` / `降级为参照` | 三选一，不许留空 |
| `by` | `docs-writer` | 记录人 |

偏差分类与默认处置：

| kind | 典型事件 | 默认 action |
| --- | --- | --- |
| `ENV` | 开窗/开空调、有人靠近 | 超 V4 → 作废重跑；未超 → 保留并标注 |
| `POWER` | USB 忘拔、电池电压跌落 | 一律作废重跑 |
| `DATA` | 缺报、重复上报、HA 重启 | V1 失败 → 作废 |
| `ORDER` | 未按 ABBA 顺序 | 登记 `BREAK-PALINDROME`，结论降级 |
| `METER` | 量程切换、采样率变更、掉线 | 视缺口时长：>10 s 作废 |
| `FW` | 烧错变体、配置漂移 | 一律作废重跑 |
| `PROC` | 一次性做了两处改动 | 一律作废重跑（违反单变量） |

## 9. 统计与报告口径

**n=2，因此只报区间，不造置信区间。**

1. 每格两个值 → 报 **`[min, max]`** 与中点 `mean = (x₁+x₂)/2`（中点只作参考，不称"均值±标准差"）。
2. 两格比较 → 报**保守差值区间**：`Δ = [min(B) − max(A), max(B) − min(A)]`。若区间跨 0，写"两次重复不足以分辨（区间跨 0）"。
3. **禁止**：t 检验、p 值、置信区间、误差棒、±σ、"显著"等词。n=2 时这些统计量的前提不成立，写出来就是伪造精度。
4. 有效位数：电流 `0.01 mA`；能量 `0.1 mJ`；百分比 `1%`；续航**不报**（§10）。
5. 每个数字后面必须能追到 `runs/<run_id>/reports/metrics.json`。报告里贴的是引用，不是重新计算。
6. 指标定义与公式见 [06-analysis.md](06-analysis.md) §2。

**表述模板**（照抄结构，替换数字）：

> 在 600 s 窗口、n=2、ABBA 顺序下，ZB1 的每报告能量为 `[a, b]` mJ，ZB0 为 `[c, d]` mJ；观测差 `Δ = [..]` mJ/报告（区间不跨 0 / 跨 0）。机制上可归因于 <poll 周期 / DTIM 唤醒 / 关联开销>，依据是 <波形低基座占比 / 参数扫描>。

## 10. 结论边界

以下四条是硬边界，越界即视为结论无效：

1. **不外推电池寿命**。10 min 窗口 + 单次供电压降不能推出"2000 mAh 能用 X 天"：缺自放电、缺温度系数、缺 DC-DC 效率曲线、缺长期漂移。任何续航数字只能写成"按本窗口平均电流线性外推的**名义值**，不构成寿命预测"，且必须与结论分栏。
2. **不外推到其他硬件**。结论只对"这块 XIAO ESP32-C5 + 这个 BME680 + 这台 AP + 这个协调器"成立。
3. **不宣称"某协议更省电"**。可写的是"在本装置、本契约、本窗口下，A 格与 B 格的能量差为 …，机制为 …"。协议栈版本、父节点实现、AP 固件都会改变结果。
4. **不把"没测到"写成"没有"**。ESP1b 只覆盖一种唤醒节奏；µA 级以下的分辨率不足时写"低于表计噪声底（上界 X µA）"，不写"约 0 µA"。

## 11. 变更控制

| 变更类型 | 处理 |
| --- | --- |
| 改 N-01…N-16 任一项 | 契约升版（v1 → v2），`experiment.yaml` 同步，**全套 10 次重跑**；不允许"只重跑受影响的两格"（时间漂移会污染跨格比较） |
| 改判据阈值（V1–V6） | 必须在看到数据**之前**改；看到数据后改阈值 = 事后调参，须在偏差表登记并降级结论 |
| 增加格 | 只有 pilot 可以追加，且不参与主结论；新增主格需要重建 2×2 并重排序 |
| 换表计 | 允许，但必须与已有格同表重测一遍做桥接（`METER-BRIDGE` 记录） |

## 12. 相关文档

- 硬件与电源路径：[01-hardware.md](01-hardware.md)
- 受控变量逐项表与机制差异：[02-controlled-variables.md](02-controlled-variables.md)
- 变体构建与运行矩阵：[03-matrix.md](03-matrix.md)
- 参考工程错误审计（本文每条规则的由来）：[04-reference-audit.md](04-reference-audit.md)
- 执行手册（可复制命令）：[05-runbook.md](05-runbook.md)
- 指标与统计：[06-analysis.md](06-analysis.md)
- 局限性：[07-limitations.md](07-limitations.md)
- 结果模板：[08-results-template.md](08-results-template.md)