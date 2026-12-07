# 02 · 受控变量

> **原则**：能强制相同的，用配置/代码强制并由脚本核对；**不能完全等同的，必须量化披露，不许假装消除**。
> 本文的每一项都对应 [00-protocol.md](00-protocol.md) §3 的契约编号（N-xx）。

---

## 1. 逐项表

| ID | 变量 | 契约值 | 如何强制 | 由谁校验 | 偏离后果 |
| --- | --- | --- | --- | --- | --- |
| **CV-01** | 开发板 | XIAO ESP32-C5（ESP32-C5HR8），同一块板 | 全程不换板；板序列号/丝印拍照存档 | 运行者（首件核对） | 换板 = 换 LDO/充电 IC 静态电流，跨格不可比 |
| **CV-02** | 传感器 | 同一颗 Grove BME680，同一块板同一位置 | 不换传感器；记录模块批次丝印 | 运行者 | 传感器差异（os 与 heater 一致性）会进入 gas 电阻与自热 |
| **CV-03** | 接线 | SDA=GPIO10、SCL=GPIO9、3V3、GND；I2C 100 kHz；地址 `0x76` | 两栈配置显式写死（见 [01-hardware.md](01-hardware.md) §2）；`check_parity` 比对 | `tools/check_parity.py` | 引脚/速率不同 → 总线电流与采样耗时不同 |
| **CV-04** | OS / SDK | Zigbee：ESP-IDF v6.1.x + esp-zigbee-lib 2.x；ESPHome：固定版本（写入 `firmware-esphome/requirements.txt`） | 版本写进构建脚本；元数据记录 `idf_version` / `esphome_version` | reviewer | 版本升级会改 PM 与 Wi-Fi 省电默认值；跨版本数据不可混 |
| **CV-05** | BME680 过采样 | `os_temp=8x`、`os_pres=4x`、`os_hum=4x` | 两栈写同一组 `bme68x_conf` 字段 / 同一 YAML 参数 | `check_parity` + 寄存器回读 | 过采样越高，测量时间越长（单次测量耗能与发热都变） |
| **CV-06** | BME680 IIR 滤波 | `filter = 3`（系数 3） | 同上 | `check_parity` | IIR 不同 → 读数平滑度不同，但**不影响**电流；影响的是 gas 稳定时间 |
| **CV-07** | 气体加热 | **320 °C / 150 ms，每次采样都点火** | 两栈同一 heater 配置；gas 周期 = 采样周期 | `check_parity` + 代码审查 | 这是本实验最容易被忽略的变量：参考工程 ESPHome 用 300 °C/100 ms、Zigbee 用 320 °C/150 ms，且 gas 周期 60 s vs 300 s（见 [04-reference-audit.md](04-reference-audit.md) R-03/R-04）。单次点火量级 mJ，但周期差 5 倍会直接改变平均电流 |
| **CV-08** | 采样周期 | **60 000 ms** | Zigbee `EXPERIMENT_SAMPLE_INTERVAL_MS=60000`（生成自 `experiment.yaml`）；ESPHome `update_interval: 60s` | `check_parity` | 周期不同 → 每天测量次数不同，能量天然不同 |
| **CV-09** | 上报周期 | **60 000 ms**（每样本必报，值不变也报） | Zigbee `EXPERIMENT_REPORT_INTERVAL_MS=60000`；固件每样本**手动发 4 条 report**（不配置 ZCL Configure Reporting，ZHA 可能另行下发）；ESPHome 每 60 s 推 4 值 | `check_parity` + 报告连续性 | 上报周期是射频占空比的主因；不一致则整张表作废。ZHA 的 Configure Reporting 若带来额外上报，须在窗口内计数并记录 |
| **CV-10** | 每次上报值数 | **4**（T / RH / P / gas） | 两栈同一 payload 结构 | `check_parity` | 4 值 vs 3 值 → 帧长不同（见 §2.2） |
| **CV-11** | 预热处理（两栈不同） | **Zigbee**：固件丢弃前 3 样本（180 s）；**ESPHome**：不丢弃，首条上报约 boot 后 60 s，前 3 条真实发出、落在分析窗口外 | Zigbee `EXP_WARMUP_SAMPLES` 计数丢弃；两栈统一在分析侧 `--warmup-s 180` 裁剪 | `tools/analyze.py` + 上报时间戳（V1） | 不做窗口裁剪 → ESPHome 的上电瞬态会进均值；做了裁剪则两栈窗口内事件数都是 10–11（见 §2.5） |
| **CV-12** | 日志 / 控制台 | 计量构建**关闭**：Zigbee 侧 `CONFIG_LOG_DEFAULT_LEVEL_NONE=y`、`CONFIG_ESP_CONSOLE_NONE=y`；ESPHome 侧 `logger` 由生成 package 统一关闭，**变体文件里不许出现 `logger`/`web_server`/`ota`**（出现即 `check_parity` FAIL） | 独立 sdkconfig（`sdkconfig.defaults.zb0/.zb1`）与变体 YAML（见 [03-matrix.md](03-matrix.md) §2）；构建脚本只允许 silent 变体进计量 | `tools/check_parity.py` + `firmware-esphome/scripts/check_variants.py` + `esphome config` 展开结果 + reviewer | 日志每 60 s 打印一行 + USJ 驱动常开 = 额外 mA 级开销与 PM 锁；**且 USJ 在位上会阻挡 light sleep** |
| **CV-13** | USB | 数据线**全程断开**（计量窗口内） | 运行前物理拔线；V3 判据要求支路电流 > 0.1 mA | 运行者 + V3 | USB 在位 = light sleep 进不去 + 供电走了 VBUS（官方 375 µA vs 15 µA，见 [01-hardware.md](01-hardware.md) §3.3） |
| **CV-14** | 电源 | **3.8 V ± 0.05 V**，BAT+ / BAT−，限流 200 mA，同一台源 | 每格开始前记录开路电压；同一源全程不换 | 运行者（元数据 `v_bat`） | 电压不同 → `∫VI dt` 不可比；低压会触发 BOD 复位（V6 失败） |
| **CV-15** | 环境 | **25 ± 3 °C**（`experiment.yaml environment.ambient_c`）、40–60 %RH、无风、无直射光 | 现场温湿度计每 10 min 记录；V4 判据 | 运行者 + V4 | 温漂改变 BME680 自热平衡与 LDO 效率；湿漂改变加热后读数 |
| **CV-16** | AP（Wi-Fi） | 2.4 GHz、**20 MHz**、**DTIM=1**（`experiment.yaml environment.dtim`）、不启用 TWT/节能代理；**AP 信道固定 1 并记录**（`experiment.yaml environment.ap_channel: 1`、`ap_bw_mhz: 20`，`check_parity` 的 `environment AP/DTIM` 校验已通过） | 路由器后台截图存档；元数据记录 | 运行者（元数据 `ap_channel`/`dtim`） | DTIM 是 ESPHome light sleep 唤醒周期的直接决定项：DTIM3 的官方平均电流是 DTIM1 的约一半（1.342 mA → 0.651 mA 量级），若中途被改，ESP1 数据整批作废 |
| **CV-17** | Zigbee 信道 | 协调器信道固定 **15**（`experiment.yaml environment.zigbee_channel`），全套运行不变 | ZHA 设置页固定；元数据记录 `zb_channel` | 运行者 | 换信道 = 换干扰环境；与 Wi-Fi 信道重叠会抬高重传率 |
| **CV-18** | 角色 / 拓扑 | Zigbee：ED 直连协调器（不经过路由）；ESPHome：STA 直连同一 AP | 入网后确认父节点就是协调器（短地址 0x0000 的邻居表项） | 运行者（元数据 `parent`） | 经路由中继 → 多一跳、多一次唤醒，功耗结构完全不同 |
| **CV-19** | CPU 频率 / DFS | 基线格（ZB0/ESP0）**160 MHz 固定**（无 PM）；低功耗格（ZB1/ESP1）**40–160 MHz**（min 40 / max 160） | Zigbee `esp_pm_config_t{.min_freq_mhz=40,.max_freq_mhz=160,.light_sleep_enable=true}`（`esp_zb_start()` 之前）；ESPHome `power_management: - platform: esp32_power_management` + `min_frequency: 40MHz` + `max_frequency: 160MHz` | `check_parity`（机器校验：ZB 侧源码常量 `ZB_CPU_MAX_MHZ=160` / `ZB_CPU_MIN_MHZ_LOW_POWER=40` 与 `CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160`；ESP 侧 `common/base.yaml` 的 `cpu_frequency: 160MHz` 与 ESP1 的 `min_frequency: 40MHz` / `max_frequency: 160MHz`；全部与 `experiment.yaml` 的 `variants.*.cpu_min_mhz/cpu_max_mhz` 比对）+ reviewer | **DFS 与 light sleep 是同一个低功耗策略因子**，不拆成第二变量（见 [00-protocol.md](00-protocol.md) §4.3）；若两栈频率边界不一致，"协议差异"里就混进了"降频差异"，无法归因 |
| **CV-20** | 上报寻址 / 重试 | Zigbee 显式寻址协调器 `0x0000`/EP1（不依赖绑定表）；两栈重试次数固定 | 代码固定；不做运行时可调 | reviewer | 依赖绑定表 → 可能零上报（参考工程 C1 的失败原因）；重试次数不同 → 失败时的能耗不同 |
| **CV-21** | 固件来源 | 每格记录 `git rev-parse HEAD`（umbrella + 子仓）与配置哈希 | 运行前打印/写入 `runs/<id>/meta.json` | 运行者 | 烧错变体是最高频事故；没有 commit 的数据不可复现 |
| **CV-22** | 时间同步 | 不启用 NTP/SNTP；两栈都不做 SNTP 轮询 | 配置中删除 `sntp`/`time` 组件 | reviewer | SNTP 会周期性唤醒网络栈，几 mA 级的隐性开销 |

**校验分工**：

- `tools/check_parity.py`负责 CV-03/05/06/07/08/09/10 的机器比对（`experiment.yaml` → 生成的 Zigbee 头文件 `firmware-zigbee/main/experiment_config.h` / ESPHome package `firmware-esphome/packages/experiment.generated.yaml`），并额外校验 CV-12（`CONFIG_ESP_CONSOLE_NONE` / `LOG_DEFAULT_LEVEL_NONE`；ESP 变体不得出现 `logger`/`web_server`/`ota`）与 ESP 变体的 power 策略（ESP0 = `none` + 无 PM；ESP1 = `light` + `power_management` 平台 + `enable_light_sleep: true`；ESP1b = `deep_sleep` 且不得叠加 light sleep）。
  **它覆盖但不等于现场正确**：CV-16/17（AP 信道/带宽/DTIM、Zigbee 信道）现在会校验 `experiment.yaml` 的记录值与 ZB keep_alive 源码常量是否一致，但**无法验证你路由器/ZHA 里真的设成了这个值**——那一层仍靠现场截图与元数据。
**它完全不覆盖**：CV-11（Zigbee 固件丢弃由代码固定，ESPHome 无丢弃；两栈都靠分析侧裁剪）、CV-13/14（USB 断开、实际电压）、CV-18（父节点）、CV-21（commit 记录）——只能靠元数据与现场检查。
- `firmware-esphome/scripts/check_variants.py` + `esphome config` 负责 ESP 侧 CV-12/19 的静态核对（三个计量变体不得出现 logger/web_server/ota；差异只允许出现在 power 策略与 deep_sleep）。
- `reviewer`负责 CV-04/12/19/22 的静态检查与"配置里到底有没有这一项"。
- 运行者负责 CV-01/02/11/13/14/15/16/17/18/21 的现场执行与元数据记录。

## 2. 无法完全等同的机制差异（必须披露，不假装消除）

四条差异是**架构固有**的，靠配置消不掉。处理方式统一为：**量化 + 写明方向 + 在结论里限定**。

### 2.1 协议栈与睡眠原语不同

| 维度 | Zigbee（802.15.4 ED） | ESPHome（Wi-Fi STA） |
| --- | --- | --- |
| 睡眠原语 | `esp_pm` light sleep + `rx_on_when_idle=false`（MAC 关联能力位，必须 `esp_zb_start()` **之前**设置） | `esp_pm` light sleep + Wi-Fi modem sleep（`power_save_mode: light`） |
| 谁决定唤醒节奏 | 父节点（协调器）的间接队列 + ED 自己的 poll 周期 | AP 的 DTIM 信标 + `listen_interval` |
| 关联/重连 | 入网一次，掉线靠 rejoin；父节点老化 64 min | 每次唤醒不必重关联（light sleep 保连接）；deep sleep 必须重关联 |
| 可观测代理量 | poll 周期（`keep_alive` ms） | DTIM × beacon 间隔（102.4 ms） |

**披露方式**：结果表里同时给出 `poll_ms` 与 `dtim`，并在结论段写"残余功耗主要由 <poll/DTIM> 决定，两者时间常数不同（5 s vs 102.4 ms），因此两格的'低基座'形状不可直接互比"。

### 2.2 帧长与空口时间不同

Zigbee 侧一个采样点会发出 **4 条独立的 ZCL Report Attributes 帧**（T / RH / P / gas 各一条，每条只带 1 个属性；`firmware-zigbee/main/zigbee_env.c` 的 publish 循环对每个量各调一次 `report_attr()`，注释写明 "One attribute + one report per quantity"），而 Wi-Fi 侧是**一条**报文带 4 个字段（含 802.11 MAC 头、QoS/加密开销与保活 ACK/Beacon 交互）。所以**同样 60 s 一次上报，空口占用的形状不同**：Zigbee 是 4 次短帧，ESPHome 是 1 次长帧。

> 对分析的影响：`tools/analyze.py` / `reports_check.py` 用 **2 s 聚类**（`REPORTS_CLUSTER_GAP_S = 2.0`）把这 4 条时间上紧邻的帧算作 **1 个采样事件**，因此 "窗口内 10–11 个采样事件" 的口径对两栈都成立；不要把 4 条帧数成 4 个事件，也不要据此认为 Zigbee 的上报率更高。

**披露方式**：不在报告里给"每帧毫秒数"（未测），只在机制解释里写"Wi-Fi 单帧空口时间长于 802.15.4，即使上报频率相同，单次上报的能量也不同"，并把它列为 ZB0/ESP0 差异的候选解释之一而非唯一解释。

### 2.3 重连/重入网行为不同

| 场景 | Zigbee | ESPHome light sleep | ESPHome deep sleep（pilot） |
| --- | --- | --- | --- |
| 掉线后 | rejoin（可能 announce 风暴） | 自动重连（不重入网） | 每次唤醒重新 boot + 关联 + DHCP |
| 单次成本 | 秒级 + 广播 | 秒级 | 1–3 s（含 DHCP，除非静态 IP） |

**披露方式**：ESP1b 的能量里**必然包含**每次唤醒的关联成本，因此它只能与"每报告能量"这个同口径指标比，不能与 light sleep 的"平均电流"直接比。运行记录里单独记 `wake_count`。

### 2.4 poll / DTIM 参数本身就是能耗旋钮

`keep_alive=3000 ms`（ZB0）与 `5000 ms`（ZB1）不同、`DTIM=1` 与 `DTIM=3` 不同，这是**低功耗变体的定义的一部分**，不是"没控好的变量"。但这也意味着"低功耗格比基线格省 X%"里混合了"睡眠深度"与"轮询频率"两个因素。

**披露方式**：

1. 在 [03-matrix.md](03-matrix.md) §3 明确写"低功耗变体 = DFS（40–160 MHz）+ light sleep + poll/DTIM 三个旋钮的组合"，并说明这三个旋钮被当作**一个**低功耗策略因子（[00-protocol.md](00-protocol.md) §4.3）。
2. 若时间允许，追加**参数扫描**（不改主表）：ZB1 用 3000/5000/30000 ms 各 1 次，ESP1 用 DTIM1/DTIM3 各 1 次，作为机制证据（对应假设 H4），单独列表、不进 2×2。

### 2.5 预热机制不对称：Zigbee 丢样本，ESPHome 不丢

**事实**（以代码为准，不靠配置名猜）：

| 栈 | 固件行为 | 证据 |
| --- | --- | --- |
| Zigbee | 前 `EXP_WARMUP_SAMPLES = 3` 个样本**丢弃、不上报**（日志 `warm-up sample discarded`） | `firmware-zigbee/main/experiment_sensor.c` 的 `warmup_left` 分支 |
| ESPHome | **没有固件级预热**：`exp_warmup_samples` / `exp_warmup_seconds` 只是 substitution 参数，生成包里没有 `filters:`、没有跳过逻辑；首条上报约 boot 后 60 s | `firmware-esphome/packages/experiment.generated.yaml`（无 filters）+ 其 `substitutions` |

**为什么这不影响 600 s 窗口的公平性**：

1. **窗口起点在 180 s**：两栈都按 `--warmup-s 180` 裁剪，ESPHome 的前 3 条（≈60/120/180 s）落在窗口边界或其外，不参与均值与能量积分。
2. **窗口内事件数一致**：两栈在 600 s 窗口内都是 **10–11 个采样事件**（V1），因为上报节奏都是 60 s（N-01/N-02）。
3. **窗口内不含 boot 瞬态**：只要窗口内没复位（V6），两栈窗口内都没有"刚上电"的样本。

**不对称会在什么情况下发作**（必须写成风险，而不是假装没有）：

- ESPHome **在窗口内重启**：boot 瞬态（Wi-Fi 关联、DHCP、首帧）直接落进窗口 → 由 V6（`meta.reboot_during_run`）拦下，整格作废。
- Zigbee **在窗口内重启**：重入网后又丢 3 个样本 → 窗口内事件数少 1–3 个 → V1（≥10）失败，同样作废。
- 两栈**都掉线未重启**：事件数不足 → V1 失败。

**披露方式**：结果表里标注两栈预热差异（Zigbee 前 3 样本不上报 / ESPHome 前 3 条真实上报但被裁剪）；结论中**禁止**写"两栈预热一致"或"都已丢弃前 3 个样本"。

## 3. 披露纪律

| 做法 | 判定 |
| --- | --- |
| 在结果表里给出 `poll_ms` / `dtim` / `zb_channel` / `ap_channel` / `meter` | ✅ 必须 |
| 在结论段用"机制上可归因于 …，依据是 …"的句式 | ✅ 必须 |
| 写"两栈完全等价，唯一变量是协议" | ❌ 禁止（§2 已证明不等价） |
| 写"差异全部来自协议栈" | ❌ 禁止（未做因子分解） |
| 把未量化的差异写成"可忽略" | ❌ 禁止；要么给数字，要么写"未量化" |

相关：[00-protocol.md](00-protocol.md) §7 有效性判据、[06-analysis.md](06-analysis.md) §5 结论写法、[07-limitations.md](07-limitations.md)。