# 04 · 参考工程错误审计

> **审计对象**：`E:\_00AE_PROJECR\esp32c5_project\zigbee_application\Temperature_Humidity_HA`（Gitee `waterguy/Temperature_Humidity_HA`，MIT）。
> **审计目的**：这份工程是"同一块板、同一个传感器、同一类问题"的前车之鉴。它的问题不在数据本身，而在**实验设计**：结论被写成了"协议属性"，实际是"测试条件的产物"。
> **本文引用行号以 2026-12-07 工作区文件为准**，逐条可用编辑器跳转核对；引用文件均未修改。

## 0. 引用缩写

| 缩写 | 文件（相对参考工程根） |
| --- | --- |
| `PC` | `docs/power-comparison-2026-12-06.md` |
| `HW` | `docs/hardware.md` |
| `RM` | `README.md` |
| `SD` | `sdkconfig.defaults` |
| `KC` | `main/Kconfig.projbuild` |
| `AM` | `main/app_main.c` |
| `ZE` | `components/interface/zigbee_env/zigbee_env.c` |
| `BME` | `components/core/bme680/bme680.c` |

## 1. 清单总览

| # | 类别 | 一句话 | 严重度 | 本仓库规避 |
| --- | --- | --- | --- | --- |
| R-01 | 设计 | USB 数据线在位 + `esphome logs` 抓串口 → USJ 挡住 light sleep，结论却建立在这批数据上 | **P0** | N-09 / N-10 / V3 |
| R-02 | 口径 | 17.14 mA 被标成 light sleep，正文又承认是 modem-sleep + DFS | **P0** | V2 + [03-matrix.md](03-matrix.md) §3 |
| R-03 | 设计 | 用同固件的 `mode wifi`（MQTT）充当 ESPHome 对照 | **P0** | 两个独立固件仓 |
| R-04 | 变量 | ESPHome 300 °C/100 ms vs Zigbee 320 °C/150 ms | P1 | N-05 / CV-07 |
| R-05 | 变量 | gas 周期 60 s vs 300 s | P1 | N-05（gas = 每次采样） |
| R-06 | 设计 | 基线构建全局 `CONFIG_PM_ENABLE=y`，基线不是"PM off" | P1 | CV-19 / ZB0 显式 `PM=n` |
| R-07 | 口径 | PM 自身 +4%，且用不同构建当基线 | P1 | 同构建基线 + 单变量 |
| R-08 | 实现 | `rx_on_when_idle` 入网后才改（无效） | **P0** | CV-20 + start 前置 |
| R-09 | 实现 | 上报依赖绑定表 → 零上报 | **P0** | CV-20 显式寻址 0x0000 |
| R-10 | 口径 | `keep_alive=3000 ms` 同时当"基线"与"低功耗待调项" | P2 | N-11 明确分档 |
| R-11 | 统计 | n=1、1 h、顺序固定、跨 10 h 混合时段 | **P0** | N-08 ABBA + n=2 + 偏差表 |
| R-12 | 硬件 | 4.9 V 经 USB/5 V 路径供电 | **P0** | N-09 + [01-hardware.md](01-hardware.md) §3 |
| R-13 | 口径 | 10 kHz 采样落 1 Hz 聚合，却用来判峰值 | P2 | N-14 + 峰值只在 PPK2 下报 |
| R-14 | 结论 | "低功耗只对 Wi-Fi 有效"——把测试条件写成协议属性 | **P0** | [00-protocol.md](00-protocol.md) §10 |
| R-15 | 结论 | 由 1 h 常供电数据外推 2000 mAh 续航 | P1 | §10 边界 1（禁止外推） |
| R-16 | 口径 | C1 零上报仍记 18–28 mA，一度视为"睡眠成立" | **P0** | V1 硬门禁 |
| R-17 | 实现 | sleepy 固件 5 min/25 min 自动回退重启 | P1 | 变体不带自动回退 |
| R-18 | 文档 | `HW:42` 称"不支持 Zigbee Sleep Device"，`AM:150-188` 已实现 sleepy | P2 | 本文即证据链 |
| R-19 | 变量 | 日志 INFO + USJ console 常开 | P1 | N-10 |
| R-20 | 环境 | 结果表无环境列，室温漂移不可见 | P1 | CV-15 + 环境记录 |

---

## 2. 逐条

### R-01 · USB 数据线在位时测"light sleep"（P0）

**做法**：B1 组（ESPHome + `esp32_power_management` + Wi-Fi PS light）在**USB 数据线在位、`esphome logs` 抓串口**的条件下采集，得到 17.14 mA，并作为"开了 light sleep 之后"的证据。

**证据**：

- `PC:43-45`：「**2026-12-07 复核更正**：本段采集全程 USB 数据线在位、`esphome logs` 在抓串口，此条件下 USJ 会把 light sleep 挡掉……所以"打开 light sleep 会明显更低"只在**断开数据线**时才成立。」
- `PC:123`：`SOC_USB_SERIAL_JTAG_SUPPORT_LIGHT_SLEEP` 在 `soc_caps.h` 里**被注释掉**；`USJ_NO_AUTO_LS_ON_CONNECTION` 的 Kconfig 帮助文本写明 "the USB Serial/JTAG **cannot work under light sleep and after waking up**"，且该选项的使能条件包含 `PM_ENABLE && ESP_CONSOLE_USB_SERIAL_JTAG_ENABLED && !SOC_USB_SERIAL_JTAG_SUPPORT_LIGHT_SLEEP`。
- `PC:127-128`：结论已自认「只要 USB 数据线插在主机上，系统就进不了 light sleep」。
- 代码侧：`SD:35` `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y` —— 控制台就长在 USJ 上，所以"插线看日志"必然触发上述条件。

**为什么是原则性错误**：这是**测量装置改变了被测对象**。不是精度问题，是"测的东西根本不存在"。而且它在同一次实验里同时污染了两组（Wi-Fi 组被抬高，Zigbee 组本来就没睡），使 12% 的差值失去了机制解释。

**本仓库规避**：

1. N-09 把"USB 数据线断开 + BAT 供电"写成硬契约，V3 用"支路电流 > 0.1 mA"证明电流确实过表。
2. N-10 计量构建关闭 console/log，从根上不需要插线看日志。
3. 排障信息全部从**协调器侧/HA 侧**取（ZHA 事件、ESPHome API 日志），不碰设备串口。
4. 若必须插线排障，该次数据标记 `VOID`，并在偏差表记 `POWER`。

### R-02 · 17.14 mA 被称作 light sleep（P0）

**证据**：

- `PC:69`：表格 B1 行的"配置"列写 `ESPHome + esp32_power_management(light sleep) + Wi-Fi PS light`，数值列 `17.14 mA`。
- `PC:82`：同一文档随后写「**B1 的 17.14 mA 实际是 modem-sleep + DFS，不是 light sleep。**」
- `PC:116`：「B1 明明开了 `esp32_power_management` + light sleep，却只到 17 mA，与官方 1.3 mA 差一个数量级。」
- `PC:131`：推论再次确认 B1 = modem-sleep + DFS。

**为什么是原则性错误**：表格的"配置"列是给人快速抄结论的。配置列写"light sleep"、正文说"不是 light sleep"，两个读者会得到两个结论。而且判据当时就有：官方同口径 1.342 mA（`PC:83`），17.14 mA 差一个数量级**本身就是"没进 light sleep"的旁证**——数据早就在喊，只是没被当成判据。

**本仓库规避**：

1. V2 把"低功耗生效"变成可计算的判据：I_avg ≤ 0.5 × 同构建基线，**且** <1 mA 占比 > 50%（H3）。
2. [03-matrix.md](03-matrix.md) §3 先写"预期机制 + 可证伪观察"，拿到数据若不符，必须解释机制判断错在哪，不许改标签。
3. 表格的"配置"列只写**实际生效**的配置，不写"打算生效"的配置；生效与否由判据决定。

### R-03 · 用同固件的 `mode wifi`（MQTT）冒充 ESPHome（P0）

**证据**：

- `RM:84`：「`mode` 的三条路径（同一固件，做功耗对比时不用重新编译）」；`RM:86-89` 列出 `zigbee` / `wifi`（Wi-Fi STA + MQTT）/ `off`。
- `RM:91-92`：「注意：`wifi` 是**同固件里的 Wi-Fi/MQTT 上游**……**不是 ESPHome 固件本身**；要和真正的 ESPHome 比功耗，仍需另烧 ESPHome 固件做对照。」
- `RM:94-95`：「测功耗的推荐流程：`mode zigbee` → 采样 10 分钟 → `mode wifi` + `reboot` → 同样 10 分钟 → `mode off` → 再 10 分钟」。
- `PC:12`：A/B 两组被描述为「唯一变量是联网固件」。

**为什么是原则性错误**：`mode wifi` 与 ESPHome 的差别不是"协议"，而是**整个固件**：任务结构、日志量、API/OTA/mDNS 组件、Wi-Fi 省电默认值、看门狗、控制台 REPL 全都不同。用它替代 ESPHome，等于把"固件差异"记到"协议差异"账上。参考工程自己在 `RM:91-92` 承认了这一点，但 `RM:94-95` 又给出会诱导人这么做的流程。

**本仓库规避**：两个**独立仓库、独立构建**（`firmware-zigbee` / `firmware-esphome`），不存在"同固件切模式"的捷径；[03-matrix.md](03-matrix.md) §1 的五个变体全部是独立产物，元数据记录 `fw_repo` + `fw_commit`。

### R-04 · 气体加热参数不一致（P1）

**证据**：

- `PC:38`：「**气体加热节奏不同**：ESPHome 每 60 s 点火（300 ℃/100 ms），Zigbee 固件每 5 min 点火（320 ℃/150 ms）。单次点火约 6 mJ，量级 <0.1 mWh/h，对 12% 的结论无实质影响，但属于非受控变量。」
- 代码侧：`BME:167-168` `.heatr_temp = 320`、`.heatr_dur = 150`；`BME:163-164` 注释说明"加热器只在测 gas 时点火，因为它会干扰芯片温度"。

**为什么是错误**：作者自己算出"单次约 6 mJ、影响 <0.1 mWh/h"——这个量级估算在 1 h 尺度上确实可忽略，**但它是在"gas 周期差 5 倍"的前提下算的**（见 R-05）。两项差异相乘后不再是噪声。更根本的问题是：一旦承认"属于非受控变量"，就不该在结论里写"唯一变量是联网方式"。

**本仓库规避**：N-05 把 heater 固定为 320 °C / 150 ms 且**每次采样都点火**，由 `check_parity` 机器比对（CV-07）；两栈参数不同则构建立即失败。

### R-05 · gas 周期 60 s vs 300 s（P1）

**证据**：

- `PC:38`（同上，ESPHome 60 s / Zigbee 300 s）。
- `KC:38-44`：**参考工程**（非本仓库）的 Kconfig 符号 `ENV_SENSOR_GAS_INTERVAL_MS`，默认 `300000`，帮助文本"Set to 0 to measure gas on every sample (not recommended)"。
- `RM:124`：「气体 5 min 一次（320 ℃ 点火）」。
- `AM:232-233`：`gas_due` 由 `GAS_INTERVAL_MS` 决定，`AM:238` 把 `gas_due` 传给 `bme680_sensor_read`。

**为什么是错误**：BME680 加热器电流约 **12 mA**（datasheet 量级），单次 150 ms 约 **2–6 mJ**（估算：12 mA × 1.8–3.3 V × 150 ms；参考工程自己估约 6 mJ，`PC:39`）——它**远小于**射频尖峰（数百 mA 量级），所以它不是"最大脉冲负载"。但 60 s 一次 vs 300 s 一次等于"每小时 60 次 vs 12 次"，在 µA 级低功耗格上仍能以百分比量级改变均值，且与 R-04 的参数差异叠加。把它写成"数百 mA"会同时误导两件事：加热器的真实成本，以及"尖峰来自射频"这一事实。

**本仓库规避**：N-05 让 gas 周期 = 采样周期 = 60 s，两栈一致（这也是"4 值每报告"的前提，N-03）。

### R-06 · 基线构建全局开 PM（P1）

**证据**：

- `SD:37-41`：注释 `# Power management (runtime-controlled: zbsleep off|pm|sleepy)`，随后 `CONFIG_PM_ENABLE=y`、`CONFIG_FREERTOS_USE_TICKLESS_IDLE=y`。
- `PC:169`：「`CONFIG_PM_ENABLE` 本身有开销 | 同固件 `zbsleep off` 实测 58.6 mA，比改 PM 前的 56.1 mA 高约 4% | 对比时以同构建的 `off` 组为基线更公平」。

**为什么是错误**：`CONFIG_PM_ENABLE` 不是"开关睡眠"，它是"允许睡眠"的编译期能力，本身带 tickless idle 与锁管理的开销。把 `PM_ENABLE=y` 编进"基线"，基线就已经不是"无电源管理"的基线了。参考工程后来意识到这点（`PC:169`），但那时数据已经采完。

**本仓库规避**：CV-19 + [03-matrix.md](03-matrix.md) §2.1 —— **ZB0 显式 `CONFIG_PM_ENABLE=n` + `TICKLESS_IDLE=n`**，ZB1 才为 `y`；两变体是两个独立 sdkconfig，不存在"运行时切换"。

### R-07 · PM 自身 +4% 且用不同构建当基线（P1）

**证据**：`PC:169`（同上）；`PC:69-70` 的 B2 组「Zigbee + `CONFIG_PM_ENABLE` + `esp_pm_configure`（射频常开）」得到 59.18 mA，相对 A2 的 56.08 mA **+5.5%**——即"开了 PM 反而更费"。

**为什么是错误**：+5.5% 与 +4% 的数量级差异说明"PM 开销"足以吃掉这类对比的全部信号。在 n=1、1 h 的设计下，这种量级的差异**无法与漂移区分**。

**本仓库规避**：① 同构建基线（V2 用"同构建"，不是"上一次构建"）；② n=2 + ABBA，让漂移对称；③ 差值报区间，区间跨 0 就写"不足以分辨"。

### R-08 · `rx_on_when_idle` 入网后才改（P0）

**证据**：

- `PC:100-103`：「**`RxOnWhenIdle` 必须在 `esp_zb_start()` 之前设置**。该位是 MAC 关联能力位，`ezbee/nwk.h` 对它写明 "DO NOT change this value after the device is joined the network"；入网后再改，父节点仍按"常开子设备"对待，睡眠无从谈起。修复：`esp_zb_set_rx_on_when_idle(false)` 提到 `esp_zb_start()` 之前（`main/app_main.c`）。」
- 修复后代码：`AM:167-173` 注释 `P0: RxOnWhenIdle is a MAC association capability bit. It MUST be set before esp_zb_start()`，随后 `AM:171` 调用 `esp_zb_set_rx_on_when_idle(false)`；`AM:184` 才是 `esp_zb_start(false)`。

**为什么是原则性错误**：这是"配置写了但没生效"的典型。若不看这一条，任何"Zigbee sleepy 也省不了电"的结论都是错的——省不了电是因为**根本没在父节点那边变成 sleepy**。

**本仓库规避**：CV-20 + [03-matrix.md](03-matrix.md) §2.1 把"start 之前"写进契约；reviewer 静态检查调用顺序（验收项）。运行侧证据：入网后父节点的邻居表应显示该子设备为 sleepy（ZHA 设备页 `Power source` / `rx_on_when_idle` 字段）。

### R-09 · 上报依赖绑定表（P0）

**证据**：

- `PC:104-107`：「**上报寻址依赖绑定表**。原 `report_attr()` 用 `ESP_ZB_APS_ADDR_MODE_DST_ADDR_ENDP_NOT_PRESENT`，即"发给绑定表里的目标"；睡眠设备可能错过 Z2M 建绑窗口，绑定表为空 → 报文无目标、Z2M 零消息。修复：改为显式寻址协调器 `0x0000` / EP1 + `ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT`。」
- 修复后代码：`ZE:162-181`，`report_attr()` 里 `.dst_addr_u.addr_short = 0x0000`、`.dst_endpoint = 1`、`.address_mode = ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT`，注释标明 `P1`。

**为什么是原则性错误**：这是"数据没通却先看功耗"的根因之一。它同时也是 R-16 的成因：零上报的情况下，电流数字再漂亮也没有意义。

**本仓库规避**：CV-20 把"显式寻址、不依赖绑定表"写死；V1 把"窗口内 ≥10 个采样事件、相邻间隔 ≤65 s"作为**第一道**门禁（判定顺序 V3 → V1 → …），数据不通不进统计。

### R-10 · `keep_alive=3000 ms` 的口径混用（P2）

**证据**：

- `PC:41`：「**Zigbee 侧 keep_alive = 3000 ms**（默认），轮询已经是最费电的一档；调到 30 s 可再降。」
- `KC:114-121`：`APP_ZIGBEE_KEEPALIVE_MS`，range 1000–60000，default `3000`，帮助文本「This is the dominant radio cost in Zigbee mode: 3 s = 1200 polls/hour, 30 s = 120 polls/hour (10x less airtime)」。
- `AM:163`：sleepy 分支把 `keep_alive` 改成 `4000`。

**为什么是错误**：同一份文档里，3000 ms 既是"基线对照"的参数，又被列为"低功耗可调项"。于是"低功耗组比基线组省"里，一部分其实是"poll 变慢了"。这不是数据错，是**归因错**。

**本仓库规避**：N-11 明确分档（ZB0 3000 ms / ZB1 5000 ms），并在 [02-controlled-variables.md](02-controlled-variables.md) §2.4 明确写"poll/DTIM 是低功耗变体的定义的一部分，降幅里混合了两个因素"，配合 H4 的参数扫描做机制证据。

### R-11 · n=1、1 h、顺序固定、跨 10 小时混合时段（P0）

**证据**：

- `PC:16-26`：A、B 各一次（`run_id` 各一个），有效时长 3 565 s / 3 560 s（≈1 h）。
- `PC:63`：「追加：低功耗改造后的对照（**同日 13:58–23:45**）」——A1/A2/B1/B2/C1/C2 六组跨越约 10 小时，顺序固定（先基线后低功耗），没有随机化也没有平衡。
- `PC:19-20`：两组有效时长差 0.14% —— 说明作者在意"时长一致"，却没在意"时段不同"。

**为什么是原则性错误**：室温、AP 负载、邻居 Wi-Fi 干扰在 10 小时内都会变。顺序固定 + 时间单向漂移 = 漂移被系统性记到"后测的那一组"头上。这是**无法用统计补救的设计缺陷**（n=1 时连"漂移有多大"都估不出来）。

**本仓库规避**：N-08 —— n=2 + ABBA 回文顺序（[00-protocol.md](00-protocol.md) §5）；同一天内完成；跨天视为不同 session；作废补跑必须插回对称位置；无法对称时登记 `BREAK-PALINDROME` 并降级结论。

### R-12 · 4.9 V 经 USB/5 V 路径供电（P0）

**证据**：`PC:11`：「同一块硬件（XIAO ESP32-C5 + Grove BME680，**CC 表供电 4.9 V**），同样 60 s 采样，唯一变量是联网固件。」

**为什么是原则性错误**：4.9 V 只能走 5V/VBUS 路径（见 [01-hardware.md](01-hardware.md) §3.2）。走 VBUS 时：① 板子在"外部供电"状态，充电 IC 与 VBUS 检测电路参与；② USB 数据线若在位，USJ 挡住 light sleep（R-01）；③ 官方数据表明仅供电路径不同，深睡电流就差 25 倍（375 µA vs 15 µA）。所以这批数据**结构上不可能**回答"电池供电下能多省"。

**本仓库规避**：N-09 —— 3.8 V 经电流表到 BAT+/BAT−，USB 数据线全程断开；[01-hardware.md](01-hardware.md) §3.3 把官方 375 µA / 15 µA 的对比写进文档，作为"为什么不能用 USB 路径"的依据。

### R-13 · 10 kHz 采样只落 1 Hz 聚合，却用来判峰值（P2）

**证据**：

- `PC:12`：「测量设备：合宙 IoT Power CC（**10 kHz 采电压/电流，1 Hz 聚合落盘**）。」
- `PC:23`：表格给出「峰值电流 237.0 mA / 284.6 mA」。
- `PC:31`：「**Zigbee 峰值更高**（+17.7%）：常供电 ED 每 3 s 轮询父节点，瞬时电流尖峰比 Wi-Fi 的 DTIM 唤醒更陡」。

**为什么是错误**：1 Hz 聚合把 10 ms 级的 TX 尖峰平均掉了，得到的"峰值"是"每 1 s 内的平均值之最大者"，不是真峰值。用它推断"尖峰更陡"属于过度解读——真正的尖峰必须靠 ≥10 kS/s 的原始波形。

**本仓库规避**：N-14 要求表计 ≥1 s 采样并按档选表；峰值只在 PPK2（原始波形）下报，且标注采样率；1 Hz 聚合数据只用于**能量/平均电流**，不用于峰值与"陡峭度"判断（[06-analysis.md](06-analysis.md) §2）。

### R-14 · "低功耗只对 Wi-Fi 有效"的因果结论（P0）

**证据**：

- `PC:78`：「**低功耗模式确实只对 Wi-Fi 生效，但原因不是"Zigbee 射频常开占着 PM 锁"**——那只是现象层面的描述。」
- `PC:80`：「真实根因是 **ESP32-C5 的 USB-Serial/JTAG 不支持 light sleep**」
- `PC:1`：文档顶部仍留着「本文档的低功耗结论已被推翻」的警示条。

**为什么是原则性错误**：修订后的"真实根因"（USJ 挡住 light sleep）是**测试条件**，不是协议属性。把它写成"低功耗只对 Wi-Fi 有效"，读者会理解成"Zigbee 这个协议天生不能低功耗"——这与 `AM:150-188` 里已实现的 sleepy 路径直接矛盾（R-18）。正确表述应该是："在 USB 数据线在位、console 走 USJ、`rx_on_when_idle` 设置时机错误、上报寻址依赖绑定表这四个条件下，两组都没能进入预期的睡眠态；因此本批数据不构成对任一协议低功耗能力的判断。"

**本仓库规避**：[00-protocol.md](00-protocol.md) §10 边界 3 —— 禁止"某协议更省电/更省不了电"的表述；只写"在本装置、本契约、本窗口下，A 与 B 的能量差为 …，机制为 …"。[05-runbook.md](05-runbook.md) §6 排障表把"睡眠没进去"的四个原因列成检查项，而不是结论。

### R-15 · 由 1 h 常供电数据外推续航（P1）

**证据**：`PC:26`：「2000 mAh 续航估算 | 31.2 h | 35.7 h | +4.5 h」

**为什么是错误**：这句话的隐含假设是"电流恒定 + 电池容量可用 + 无自放电 + 无温漂 + DC-DC 效率恒定"。对 55–65 mA 的常供电设备，线性外推的误差可能到 ±20%；对 µA 级设备误差更大（自放电与静态电流同量级）。写进表格会让人当成"结论"。

**本仓库规避**：[00-protocol.md](00-protocol.md) §10 边界 1 —— 禁止外推；若必须给量级，只能写"按本窗口平均电流线性外推的**名义值**，不构成寿命预测"，且与结论分栏。

### R-16 · 零上报仍记 18–28 mA（P0）

**证据**：

- `PC:71`：C1 行「Zigbee sleepy ED（`rx_on_when_idle=0` + poll 30 s）| **18–28 mA**（PM 锁已释放）| — | — | **未打通：零上报，按判据作废**」。
- `PC:89`：「C1 的真实失败原因（已按证据修正）：睡眠波形成立，但 Z2M 零上报。」
- `PC:132`：「C1 的 18–28 mA 同样是"PM 锁释放后的低基座"，不是 light sleep。」
- `PC:148`：「**反例（本次教训）**：C1 的 18–28 mA 曾被视为"睡眠成立"，但同期 Z2M 零上报 → 按本判据应直接作废」。

**为什么是原则性错误**：它暴露了一个真实的流程漏洞——**判据是事后补的**。`PC:134-141` 的"有效性判据"是 2026-12-07 增补的，而 C1 的数据在此之前就被记录并（一度）被解释。事后补判据必然带有"让已有数据通过"的倾向。

**本仓库规避**：判据前置（[00-protocol.md](00-protocol.md) §7 在实验前定稿），且 V1 是**第一道**门禁；`VOID` 的运行只进偏差表，不进结果表（[08-results-template.md](08-results-template.md) §1 有独立"作废"区）。

### R-17 · sleepy 固件自带自动回退重启（P1）

**证据**：`AM:42-60` `sleepy_watchdog_task`：5 min 未入网 → 回退 `APP_ZB_LP_OFF` 并 `esp_restart()`（`AM:46-51`）；25 min 硬时间盒 → 同样回退重启（`AM:53-59`）。

**为什么对我们是风险**：这个设计对"防止设备变砖"很好，但**对 10 min 窗口是致命干扰**：若窗口跨过 25 min 边界（预热 + 排障很容易超），设备会在采集过程中重启 → V6 失败，且电流曲线出现一次"启动 + 重入网"高峰。参考工程没踩到，只是因为它每次只跑 1 h 且中途手动切换。

**本仓库规避**：变体**不带**自动回退；回退由运行者手动执行（断电重烧 baseline 变体）。若为了安全必须保留看门狗，时间盒必须 >> 单次运行总时长（预热 180 s + 窗口 600 s + 余量），且在元数据记录 `watchdog_timebox_s`。

### R-18 · 文档与实现自相矛盾（P2）

**证据**：

- `HW:42`：「**ESP32-C5 不支持 Zigbee Sleep Device**（截至 ESP-IDF v6.1 / esp-zigbee-lib 2.x），因此设备为常供电 End Device，功耗约数十 mA。」
- 但 `AM:150-188` 已实现 `APP_ZB_LP_SLEEPY`：`AM:155` 注释 `sleepy : light sleep + rx_on_when_idle=0, long poll (C1)`，`AM:170-173` 设置 `rx_on_when_idle(false)`，`AM:176` 打印 `sleepy (rx off after join, poll 5 s)`。
- `RM:122` 也仍写着「**常供电 End Device**：ESP32-C5 的 Zigbee Sleep Device 尚未支持……因此本设备为非睡眠终端设备」。

**为什么是错误**：这不是"代码错"也不是"文档错"，而是**两处描述的是不同时间点的事实**，却没有一处说明"哪一版为准"。任何人只看 `HW:42`/`RM:122` 都会得出"Zigbee 不可能省电"的结论（正是 R-14 的同一个坑）。

**本仓库规避**：本仓库的"能力声明"只有一处来源——[03-matrix.md](03-matrix.md) §1 的变体表 + 各自的验收结果；文档里凡涉及"支持/不支持"的断言，必须附**本次实测证据**（commit + run_id），否则写"待验证"。

### R-19 · 日志与控制台常开（P1）

**证据**：

- `SD:27-29`：`# Logs` → `CONFIG_LOG_DEFAULT_LEVEL_INFO=y`
- `SD:31-35`：注释说明控制台跑在 USJ 上（`interval`/`gas`/`status` REPL），随后 `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y`。
- 运行期影响：`AM:262-263` 每个预热样本打一行、`AM:268-270` 每次采样打一行（INFO 级），`AM:310-311` 启动 console。

**为什么是错误**：每 60 s 一次同步串口输出会把 CPU 从 idle 拉起来，且 USJ 驱动常驻会持 PM 锁（R-01）。在 mA 级基线上这是几个百分点的系统性偏差；在 µA 级低功耗格上会是**数倍**。

**本仓库规避**：N-10 —— 计量构建 `LOG_DEFAULT_LEVEL_NONE` + `CONSOLE_NONE`；ESPHome `logger: level: NONE` + `baud_rate: 0`。排障用独立 debug 变体，其数据不进统计。

### R-20 · 结果表没有环境列（P1）

**证据**：`PC:16-26` 的原始数据表只有 run_id / 有效时长 / 电量 / 平均电流 / 平均功率 / 峰值 / 波动 / 续航，**没有室温、湿度、气压、AP 信道、表计型号**等字段；`PC:36-46` 的"测量口径"一节用文字补了部分差异，但不在数据行上。

**为什么是错误**：环境字段缺失时，跑完发现两组差 10% 就无法判断是机制还是室温升了 2 °C。参考工程用"文字说明"替代"结构化字段"，导致无法做回归/排除。

**本仓库规避**：CV-15 + [03-matrix.md](03-matrix.md) §6 的 `meta.json` 字段表（`env_start`/`env_end`/`ap_channel`/`dtim`/`v_bat`/`meter` 等强制字段）；V4 用 `|ΔT| ≤ 1.5 °C`、`|ΔRH| ≤ 5 %RH` 做判据而不是靠回忆。

---

## 3. 从审计到契约的映射

| 契约 | 主要针对的错误 |
| --- | --- |
| N-01/N-02/N-03 | R-04、R-05（周期与值数不一致） |
| N-05 | R-04、R-05（heater 与 gas 周期） |
| N-06/N-07 | R-11（窗口与预热不明确） |
| N-08 | R-11（无重复、顺序固定） |
| N-09 | R-01、R-12（USB / 5 V 路径） |
| N-10 | R-19、R-01（日志与 USJ） |
| N-11/N-12 | R-10（poll/DTIM 口径混用） |
| N-14 | R-13（采样率与峰值判读） |
| N-15/N-16 | R-16（零上报仍记功耗） |
| V1–V6 | R-02、R-16（判据事后补） |
| §10 结论边界 | R-14、R-15（因果过度推断与外推） |

## 4. 复现本文的证据

```powershell
# 在参考工程根执行，逐条核对行号（只读，不修改）
$ref = "E:\_00AE_PROJECR\esp32c5_project\zigbee_application\Temperature_Humidity_HA"
Select-String -Path "$ref\docs\power-comparison-2026-12-06.md" -Pattern "USB 数据线在位|17.14|RxOnWhenIdle|绑定表|keep_alive|只对 Wi-Fi 生效|4.9 V|10 kHz|2000 mAh"
Select-String -Path "$ref\sdkconfig.defaults" -Pattern "PM_ENABLE|TICKLESS|CONSOLE_USB_SERIAL_JTAG|LOG_DEFAULT_LEVEL"
Select-String -Path "$ref\main\Kconfig.projbuild" -Pattern "GAS_INTERVAL_MS|KEEPALIVE_MS|WARMUP_SAMPLES"
Select-String -Path "$ref\main\app_main.c" -Pattern "rx_on_when_idle|esp_zb_start|sleepy_watchdog|keep_alive"
Select-String -Path "$ref\components\interface\zigbee_env\zigbee_env.c" -Pattern "ADDR_MODE|0x0000"
Select-String -Path "$ref\components\core\bme680\bme680.c" -Pattern "heatr_temp|heatr_dur"
```

> 注：`Select-String` 输出的行号按字节行计数，与本机编辑器一致；若用 `Get-Content` 索引，中文文件可能因编码识别问题错行，请以编辑器/`Select-String` 为准。

## 5. 版权与使用边界

参考工程为 **MIT**（其 `LICENSE`）。本文只做**缺陷分析与引用**（批评性引用，含短摘录），不复制其代码到本仓库。若后续复用其任何源文件，须在仓库根 README「致谢与第三方代码」登记来源与许可证（依第三方代码纪律）。Bosch BME68x SensorAPI 为 **BSD-3-Clause**，本项目若 vendor 需保留版权声明。