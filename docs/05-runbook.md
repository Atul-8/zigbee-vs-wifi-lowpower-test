# 05 · 执行手册（Runbook）

> **状态**：命令已按仓库实际产物改写（`firmware-zigbee/build.ps1`、`firmware-esphome/.venv` + `variants/*.yaml`、`tools/power/*`）。
> **已落地**：`experiment.yaml`、`tools/gen_configs.py`、`tools/check_parity.py`、`tools/analyze.py`、`tools/reports_check.py`、`tools/power/{ppk2,iotpower_cc,canonical}.py`、`firmware-esphome`（四个变体已通过 ESPHome 2026.11.2 `esphome config`）、`firmware-zigbee` 源码与 `build.ps1`。
> **未验证**：Zigbee 固件**尚未编译**（`idf.py build` 未跑）；PPK2 采集路径**未在硬件上验证**（`tools/power/ppk2.py` 自述 "NOT verified on hardware"）；`tools/power/iotpower_cc.py` 同理。凡未实测的命令，执行后必须在偏差表登记"首次执行"结果。
> **纪律**：一次只改一处；任何与本文不符的操作都要进偏差表（[08-results-template.md](08-results-template.md) §7）。

---

## 0. 会话变量（每次开新窗口先执行一次）

```powershell
$Repo   = "E:\_00AE_PROJECR\esp32c5_project\zigbee_application\zigbee_vs_esphome"
$Zb     = "$Repo\firmware-zigbee"
$Es     = "$Repo\firmware-esphome"
$EsCli  = "$Es\.venv\Scripts\esphome.exe"
$Runs   = "$Repo\runs"
$Run    = "2026-12-08-zb1-r1"          # 改成当前格
$RunDir = "$Runs\$Run"
$Variant = "zb1"                        # 本格的固件变体：zb0 / zb1 / esp0 / esp1 / esp1b
New-Item -ItemType Directory -Force -Path $RunDir | Out-Null
```

ESP-IDF（只有 Zigbee 侧需要；`build.ps1` 会自己找 IDF，找不到时显式给 `-IdfPath`）：

```powershell
. C:\Espressif\tools\Microsoft.v6.1.PowerShell_profile.ps1   # 若用 EIM 安装
idf.py --version
```

## 1. 一次性前置（整个 session 只做一次）

### 1.1 Home Assistant / ZHA

- [ ] HA 已装 **ZHA**，协调器在线（设置 → 设备与服务 → ZHA → 显示"已连接"）
- [ ] 协调器**信道固定 15**（`experiment.yaml environment.zigbee_channel`）：ZHA → 配置 → 无线电设置，保存后**不再改**
- [ ] 关闭"自动信道迁移"类选项（若有）
- [ ] 记录：`zb_channel`、协调器型号、HA 版本 → 写入 [08-results-template.md](08-results-template.md) §2

### 1.2 2.4 GHz AP

- [ ] 2.4 GHz：**信道 1**、带宽 **20 MHz**、**DTIM = 1**
- [ ] 关闭 TWT / 节能代理 / band steering（会把 STA 推到 5 GHz）
- [ ] 5 GHz 与 2.4 GHz **不同 SSID**（ESPHome 只连 2.4 GHz 那个）
- [ ] 路由器后台截图存档到 `$RunDir\ap-settings.png`
- [ ] 记录 `ap_ssid` / `ap_channel` / `ap_bw_mhz` / `dtim`

> DTIM 是 ESPHome light sleep 唤醒周期的直接决定项。DTIM=1 表示每个信标（102.4 ms）都可能唤醒；改成 3 会让平均电流接近减半，**中途改动等于整批数据作废**（[02-controlled-variables.md](02-controlled-variables.md) CV-16）。

### 1.3 表计与供电路径

- [ ] 表计选型符合 [01-hardware.md](01-hardware.md) §4（低功耗格必须 PPK2 或标定过的 INA228）
- [ ] 噪声底标定（60 s，负载 10 kΩ），结果写入 `meta.json.meter_noise_ua`
- [ ] 直流源 3.8 V / 限流 200 mA，**输出关闭**
- [ ] BAT+ / BAT− 接线就位但**未加电**；USB 数据线仍在（烧录阶段需要）

```powershell
# 列出 PPK2 串口（不采集，只探测；依赖可选包 ppk2-api）
python -m tools.power.ppk2 --list-devices
```

> 若没有 PPK2：用厂商上位机（nRF Connect Power Profiler / 合宙 IoT Power 上位机）导出 CSV，再用 §3G 的 `tools.power.iotpower_cc` 或 `tools.power.canonical` 转成 `samples.csv`。本仓库**没有单独的采集封装脚本**，采集入口只有 `tools/power/*`。

### 1.4 目录与模板

```powershell
Copy-Item "$Repo\docs\08-results-template.md" "$RunDir\notes.md" -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path "$RunDir\reports" | Out-Null

# meta.json 必须由模板创建：analyze.py 只读它，不生成它
Copy-Item "$Repo\docs\meta-template.json" "$RunDir\meta.json" -ErrorAction SilentlyContinue

```

## 2. 每次 session 开始（10 分钟）

```powershell
# 0) 三仓状态与版本（写进 meta）
git -C $Repo rev-parse --short HEAD
git -C $Zb   rev-parse --short HEAD
git -C $Es   rev-parse --short HEAD
git -C $Repo status --short

# 1) 环境读数（手工抄进模板 §2）：温湿度计放在传感器同高度、距板 20 cm

# 2) 表计探测（见 §1.3）
python -m tools.power.ppk2 --list-devices
```

## 3. 单格流程（A → H）

以 ZB1 为例；其它格只改 `$Variant` 与对应命令。

### A. 构建

**Zigbee（ZB0 / ZB1）**——用仓库自带脚本，变体只通过 sdkconfig 片段表达：

```powershell
cd $Zb
.\build.ps1 -Variant $Variant          # zb0 或 zb1；构建目录 build\<variant>\
# 入网排障时才用（会给固件带 console+日志，功耗数值作废）：
# .\build.ps1 -Variant $Variant -Debug
```

```powershell
# 闸门：确认 PM / console / log 三项与本格变体一致
Select-String -Path "$Zb\build\$Variant\sdkconfig" -Pattern "CONFIG_PM_ENABLE|CONFIG_FREERTOS_USE_TICKLESS_IDLE|CONFIG_LOG_DEFAULT_LEVEL|CONFIG_ESP_CONSOLE_NONE|CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG"
```

**ESPHome（ESP0 / ESP1 / ESP1b）**——变体文件是 `variants/esp0-baseline.yaml`、`variants/esp1-light-sleep.yaml`、`variants/esp1b-deep-sleep.yaml`：

```powershell
cd $Es
python scripts\check_variants.py                       # 不需要 ESPHome 的静态校验（受控变量 + 禁止项）
& $EsCli config variants\esp1-light-sleep.yaml         # 权威校验（ESPHome 2026.11.2）
& $EsCli compile variants\esp1-light-sleep.yaml
```

**闸门**：`esphome config` 输出里必须能看到 `power_save_mode: light`、`update_interval: 60s`、`enable_light_sleep: true`、`min_frequency: 40MHz`、`max_frequency: 160MHz`，且**展开结果里不出现 `logger` 组件**（契约要求完全省略；已用 `esphome config` 确认四配置均无 logger，但每次换变体仍要复看这一行，出现即停）。Zigbee 侧 `sdkconfig` 里必须能看到 `PM_ENABLE=y`（ZB1）或 `=n`（ZB0）。看不到就停，不要"先烧了再说"。

### B. 烧录（USB 在位）

```powershell
# 找串口（XIAO 的 COM 口是芯片内置 USB-Serial/JTAG）
Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -match "COM\d+" } | Select-Object Name
```

```powershell
# Zigbee
cd $Zb
idf.py -B build\$Variant -p COM4 flash        # build.ps1 结束时也会打印这条
```

```powershell
# ESPHome
cd $Es
& $EsCli upload variants\esp1-light-sleep.yaml --device COM4
```

> 烧录后设备可能停在 ROM 下载模式（`boot:0x8 DOWNLOAD`）。按板上 RST 或拔插 USB 复位；不要用 DTR/RTS 手动脉冲（仓库根 烧录说明）。

### C. 入网 / 连接

**Zigbee（ZB0/ZB1）**

1. HA → 设置 → 设备与服务 → ZHA → **添加设备**（协调器进入允许入网）
2. 设备上电，等待入网（ZHA 页面出现新设备）
3. 若 5 分钟内未出现：断电重试一次；两次失败 → 排障表 T2

记录：入网时间、短地址、父节点（应为协调器 `0x0000`）、`zb_channel`。

**ESPHome（ESP0/ESP1/ESP1b）**

```powershell
# 走网络 API 看日志，不插 USB（关键：不触发 USJ 锁）
cd $Es
& $EsCli logs variants\esp1-light-sleep.yaml
```

在 HA 里确认 4 个实体（`exp_temperature` / `exp_humidity` / `exp_pressure` / `exp_gas_resistance`）都出现且 gas 非 0。记录：IP、首次上线时间。

### D. 确认"连续 3 条上报"（拔 USB 的闸门）

**逐条记录时间戳**（填 [08-results-template.md](08-results-template.md) §3），间隔按统一口径：**60 s ± 5 s**（与 `tools/analyze.py`、`tools/reports_check.py` 的默认容忍一致；不要用 ±2 s 卡自己）。

| # | 时间戳（本地） | 间隔(s) | 4 值齐全 | gas>0 |
| --- | --- | --- | --- | --- |
| 1 | | — | ☐ | ☐ |
| 2 | | | ☐ | ☐ |
| 3 | | | ☐ | ☐ |

三条不全 → **不许拔 USB**，回排障表 T6。

> **两栈的"前 3 条"不是一回事**：Zigbee 固件会丢弃前 3 个样本（180 s 内**没有任何上报**），所以你看到的第一条上报已在 180 s 之后；ESPHome **没有固件级预热**，boot 后约 60 s 就发出第 1 条，这 3 条是**真实上报**（只是分析窗口从 180 s 起，会把它们裁掉）。因此 ESPHome 侧不要因为"看到数据了"就以为预热已结束，也不要因为"Zigbee 一直没数据"就以为坏了——先看是否还没走完 180 s。

> 整段窗口的通过条件是：**窗口内 ≥10 个采样事件（600 s 边界允许 10–11 个），相邻间隔全部 ≤ 65 s**（= 60 s ± 5 s）。缺 2 个即 `VOID`。

### E. 拔 USB → 接 BAT

1. 关闭直流源输出（先关再动线）
2. 拔下 USB 数据线（目视确认，含转接头）
3. 把表计串入 BAT+ 高侧；GND 单点汇合（[01-hardware.md](01-hardware.md) §3.1）
4. 开启直流源 3.8 V / 200 mA
5. 观察表计：支路电流应 > 0.1 mA（V3）；同时确认仍在出数（等 1 个周期）
6. 记录 `t_usb_off`、`v_bat`（万用表实测）
7. 填 `meta.json`（模板：`docs/meta-template.json`）：`variant`/`replicate`/`seq`/`meter`/`meter_sr_hz`/`supply_v`/`v_bat`/`usb_off_at`/`env_start`/`env_end`/`fw_commit`；窗口按 §3F 的路径设 `window_start_s`/`window_end_s`（标准 0/600，异常 180/780）

```powershell
$tOff = (Get-Date).ToString("o"); $tOff | Tee-Object -Append "$RunDir\timeline.txt"
```

> 若切换后设备重启（HA 实体 `unavailable` 后恢复 / ESPHome 日志出现 boot 行）→ 走 [00-protocol.md](00-protocol.md) §6 的**异常路径**：采集 780 s，前 180 s 当预热裁剪。注意两栈表现不同：Zigbee 重启后 180 s 内**无上报**；ESPHome 重启后 60 s 就开始**正常上报**（这些帧会被裁掉，但可以用来确认数据通路已恢复）。

### F. 启动采集（先选一条路径，两条互斥）

**先决定窗口口径**——选错会出现"采 600 s 又要求 180 s 预热"的矛盾（窗口只剩 420 s，必判 `window_short`）：

| 路径 | 何时用 | 采集时长 | `meta.json` | `analyze.py` 参数 |
| --- | --- | --- | --- | --- |
| **A 标准** | 切到 BAT 后设备**没有重启**，且 §3D 的连续 3 条上报已确认；采集从"窗口内首条上报"起算 | **600 s** | `window_start_s: 0`、`window_end_s: 600` | **不要传** `--warmup-s 180` |
| **B 异常** | 切换电源导致**复位**，或必须从 boot 起算 | **780 s** | `window_start_s: 180`、`window_end_s: 780` | 可传 `--warmup-s 180`（与 meta 一致） |

> `analyze.py` 的窗口优先取 `meta.window_start_s`/`window_end_s`；两者都存在时，`--warmup-s` 不再影响窗口起点。所以**路径 A 传 180 不会报错但会误导**，路径 B 不传则可能靠默认 180 蒙对——请按上表成对填写。

**A 标准路径（600 s）**：

```powershell
python -m tools.power.ppk2 `
  --out "$RunDir\samples.csv" `
  --duration 600 `
  --rate 10000 `
  --mode ampere `
  --port COM7
```

**B 异常路径（780 s，前 180 s 供裁剪）**：

```powershell
python -m tools.power.ppk2 `
  --out "$RunDir\samples.csv" `
  --duration 780 `
  --rate 10000 `
  --mode ampere `
  --port COM7
```

- `--mode source` 是"表计自己供电"，那时必须断开外部直流源并用 `--voltage-mv 3800`；**两种只能选一种**，写进 `meta.json.meter_mode`。
- 采集结束会同时写 `samples.ingest.json`（表计型号、采样率、覆盖率）；覆盖率 < 0.98 会告警 → 该次重跑。

**没有 PPK2 时**（基线格可用）：厂商上位机导出 CSV → 转成 `samples.csv`：

```powershell
# 合宙 IoT Power CC 导出
python -m tools.power.iotpower_cc --in "$RunDir\meter-export.csv" --out "$RunDir\samples.csv"
# 其它表计 / 手工整理过的 CSV
python -m tools.power.canonical --in "$RunDir\meter-export.csv" --out "$RunDir\samples.csv"
```

**采集中要做的事**（只有这三件）：

- [ ] 第 0 分钟记一次环境（温度、湿度）
- [ ] 第 5 分钟记一次环境
- [ ] 第 10 分钟记一次环境，并在 `timeline.txt` 记 `t_end`

**采集中不要做的事**：不要开串口、不要打开 HA 的"重新配置设备"、不要跑 OTA、不要碰板子、不要开关门/空调。

### G. 分析

```powershell
# 1) 指标（读 samples.csv + meta.json）
#    路径 A（meta 0/600）：不要传 --warmup-s
python "$Repo\tools\analyze.py" --run "$RunDir" --window-s 600 --plot
#    路径 B（meta 180/780）：与 meta 一致
# python "$Repo\tools\analyze.py" --run "$RunDir" --window-s 600 --warmup-s 180 --plot

# 2) 报告连续性（若有 reports.csv：由协调器/HA 侧导出）
python "$Repo\tools\reports_check.py" --reports "$RunDir\reports.csv" `
  --min-events 10 --max-events 11 --max-interval 65 --cluster-gap 2

# 3) 严格模式：有效性不通过就退出码 3，方便脚本化
python "$Repo\tools\analyze.py" --run "$RunDir" --require-valid
```

> `analyze.py` 会打印一行 `2000 mAh 续航粗估`。**该值只能当量级参考，不得写进结论**（[00-protocol.md](00-protocol.md) §10 边界 1）；报告里若引用，必须写成"按本窗口平均电流线性外推的名义值"。

### H. 归档与断电

```powershell
# 归档校验：samples.csv / samples.ingest.json / meta.json / reports 四件套
Get-ChildItem $RunDir -Recurse | Select-Object FullName,Length
```

1. 关闭直流源输出 → 断开 BAT 线 → 拔表计
2. 插 USB（下一格要烧录）
3. 在 [08-results-template.md](08-results-template.md) 对应行填 `samples.csv` 与 `reports\metrics.json` 路径
4. 按 [03-matrix.md](03-matrix.md) §4 的顺序进入下一格（**不要跳格、不要重排**）

`$RunDir` 最终形态：

```
runs/2026-12-08-zb1-r1/
├── meta.json                 # 03-matrix §6 字段
├── samples.csv               # 规范样本：time_s,voltage_v,current_a
├── samples.ingest.json       # 表计/采样率/覆盖率（PPK2 或 canonical 生成）
├── meter-export.csv          # 表计原生导出（转换前原样保留，便于复核）
├── reports.csv               # 协调器/HA 侧上报时间戳（V1 用；可选则注明"无"）
├── timeline.txt              # 关键时间点
├── ap-settings.png           # 首次 session 拍一次
├── deviations.md             # 偏差记录（空也要有）
├── notes.md                  # 观察记录（照 08 模板）
└── reports/
    ├── metrics.json
    ├── summary.md
    └── current_vs_time.png   # --plot 生成
```

## 4. 命令速查

| 目的 | 命令 |
| --- | --- |
| 激活 IDF | `. C:\Espressif\tools\Microsoft.v6.1.PowerShell_profile.ps1` |
| 列串口 | `Get-CimInstance Win32_PnPEntity \| Where-Object { $_.Name -match "COM\d+" } \| Select Name` |
| Zigbee 构建（推荐） | `cd firmware-zigbee; .\build.ps1 -Variant zb1` |
| Zigbee 构建（等价手写） | `idf.py -B build\zb1 -D IDF_TARGET=esp32c5 -D SDKCONFIG=build\zb1\sdkconfig -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.zb1" build` |
| Zigbee 烧录 | `idf.py -B build\zb1 -p COM4 flash` |
| Zigbee 监视（**禁止在计量窗口内用**） | `idf.py -B build\zb1 -p COM4 monitor` |
| ESPHome 静态校验 | `cd firmware-esphome; python scripts\check_variants.py` |
| ESPHome 校验 | `.\.venv\Scripts\esphome.exe config variants\esp1-light-sleep.yaml` |
| ESPHome 编译 | `.\.venv\Scripts\esphome.exe compile variants\esp1-light-sleep.yaml` |
| ESPHome 烧录 | `.\.venv\Scripts\esphome.exe upload variants\esp1-light-sleep.yaml --device COM4` |
| ESPHome 远程日志（走 API，不插 USB） | `.\.venv\Scripts\esphome.exe logs variants\esp1-light-sleep.yaml` |
| 表计探测 | `python -m tools.power.ppk2 --list-devices` |
| PPK2 采集 | `python -m tools.power.ppk2 --out runs\<run>\samples.csv --duration 600 --rate 10000 --mode ampere --port COM7` |
| IoT Power CC 摄入 | `python -m tools.power.iotpower_cc --in runs\<run>\meter-export.csv --out runs\<run>\samples.csv` |
| 通用 CSV 摄入 | `python -m tools.power.canonical --in runs\<run>\meter-export.csv --out runs\<run>\samples.csv` |
| 分析（路径 A，meta 0/600） | `python tools\analyze.py --run runs\<run> --window-s 600 --plot` |
| 分析（路径 B，meta 180/780） | `python tools\analyze.py --run runs\<run> --window-s 600 --warmup-s 180 --plot` |
| 报告连续性 | `python tools\reports_check.py --reports runs\<run>\reports.csv --min-events 10 --max-events 11 --max-interval 65` |
| 契约一致性 | `python tools\check_parity.py`（退出码 2 = 有 PENDING 产物） |
| 重新生成配置 | `python tools\gen_configs.py` + `python -m unittest discover -s tools/tests -v` |

## 5. 每格结束的 30 秒自检

- [ ] `samples.csv` 行数 ≈ 600 × 采样率（PPK2 10 kS/s → 6e6 行级；1 Hz → 600 行）
- [ ] `samples.ingest.json` 存在且覆盖率 ≥ 0.98
- [ ] `metrics.json` 里 `valid_s ≥ 590`、`n_reports ≥ 10`（正常 10–11）、相邻间隔 ≤ 65 s
- [ ] `frac_below_1mA` 已计算（低功耗格应 > 50%）
- [ ] `deviations.md` 存在（没有偏差就写"无"并签名）
- [ ] 模板对应行已填路径，未留空

## 6. 排障表

| # | 现象 | 最可能原因 | 检查 | 处置 |
| --- | --- | --- | --- | --- |
| **T1** | 设备未被枚举（无 COM 口） | ① 线是"只充电线"② USB 处于下载模式未复位 ③ 驱动/端口被占用 | 换一根确认能传数据的线；设备管理器看是否有未知设备；`idf.py -p COM4 flash` 是否报 `Failed to connect` | ① 换线 ② 按 RST 或拔插复电 ③ 关掉占用串口的程序（`esphome logs`、串口助手、另一个 `idf.py monitor`） |
| **T2** | ZHA 面试失败（添加设备超时/设备不出现） | ① 协调器未开允许入网 ② 设备 NVS 里残留旧网络 ③ `rx_on_when_idle`/steering 逻辑问题 ④ 距离/干扰 | ZHA 页面是否显示"允许加入"倒计时；设备是否反复 announce；协调器信道是否 = 15 | ① 重新开允许入网（60 s 窗口内上电）② `idf.py -p COM4 erase-flash` 后重烧 ③ 回查 `esp_zb_set_rx_on_when_idle(false)` 是否在 `esp_zb_start()` **之前**（[04-reference-audit.md](04-reference-audit.md) R-08）④ 靠近协调器 1 m 内重试 |
| **T3** | ESPHome 连不上 API（`esphome logs` 超时 / HA 显示不可用） | ① 设备连到 5 GHz 或连错 SSID ② `manual_ip` 冲突 ③ 防火墙挡 6053 ④ 设备在 deep sleep（ESP1b 正常现象） | 路由器 DHCP 列表里找设备；`ping <ip>`；HA 的 ESPHome 集成条目状态 | ① 确认 SSID 是 2.4 GHz 那个 ② 改静态 IP ③ 放行 6053/tcp ④ ESP1b 属正常，改用"每次唤醒窗口内抓一次日志" |
| **T4** | 表计漂移 / 量程切换毛刺 / 数据掉线 | ① 自动量程在 µA↔mA 之间反复切 ② 上位机句柄丢失 ③ 采样率被改 ④ `samples.csv` 时间戳非严格递增 | `samples.ingest.json` 的覆盖率与采样率；`analyze.py` 是否报 `not strictly increasing` | ① 锁定量程 ② 重启上位机服务、**采集中不要让设备重启** ③ 采样率写进 `meta.json`，改了就作废 ④ 重新导出并规范化，不要手工排序 |
| **T5** | 睡眠电流异常（低功耗格电流没下去，> 0.5 × 基线） | ① USB 数据线还在（USJ 锁）② PM 没编译进去/没调用 `esp_pm_configure` ③ `rx_on_when_idle` 设置时机错 ④ `power_management` 平台没生效 ⑤ 日志/console 还开着 | ① 目视 + V3 ② `Select-String build\<variant>\sdkconfig -Pattern PM_ENABLE` ③ 看 `esp_zb_start()` 前后顺序 ④ `esphome config` 展开结果里是否有 `esp32_power_management` 与 40/160 MHz ⑤ `CONFIG_LOG_DEFAULT_LEVEL` 是否为 `NONE`、展开结果里是否出现 logger | 按 ①→⑤ 顺序逐个排除；**每次只改一处**并重跑该格；改完仍不下 → 该格判 `VOID`，写"睡眠未生效"，**不许**当作"该协议不能低功耗"（[04-reference-audit.md](04-reference-audit.md) R-14） |
| **T6** | 数据断流（采集期间零上报/缺报） | ① 协调器侧绑定表为空/寻址错 ② 父节点丢包 ③ Wi-Fi 掉线重连 ④ 设备复位 ⑤ HA 重启 | ① 是否显式寻址 `0x0000`（[04-reference-audit.md](04-reference-audit.md) R-09）② ZHA 设备 `last_seen` ③ ESPHome 日志 boot 行 ④ `timeline.txt` 与 `samples.csv` 的尖峰对齐 | 任一命中 → **V1 失败，整格作废**；先修数据通路再测功耗，绝不允许"零上报记电流"（R-16） |
| **T7** | 采集中设备重启（曲线出现启动尖峰） | ① 直流源限流触发 ② 电压跌落 ③ 看门狗/自动回退 ④ 手动碰线 | `samples.csv` 是否出现 mA→A 级尖峰；`v_bat` 记录；固件是否有自动回退时间盒（[04-reference-audit.md](04-reference-audit.md) R-17） | 提高限流到 300 mA（仍 < 500）；缩短单次运行；关闭自动回退；该次作废重跑 |
| **T8** | `esphome config` / `idf.py build` 失败 | ① 版本不匹配 ② 缺离线组件（构建机无外网）③ YAML 键名错 | 读完整报错；`idf.py --version`；`& $EsCli version`；`python scripts\check_variants.py` 的报错行 | 按报错修；构建机缺组件按仓库根 离线预置流程；**不要**为了让编译过而删掉契约项（PM/logger/60 s） |
| **T9** | `analyze.py` 退出码 3（`--require-valid` 失败） | 有效性判据不过 | 看 `reports\metrics.json` 的 `validity.valid` / `validity.reasons[]` / `validity.checks{}`（原因码如 `too_few_events`、`median_above_sleep_threshold`、`window_short`），以及 `reports\summary.md` 的 `validity:` 行 | 按 `reports_check.py` 的原因码回到 §3D/§3F 修正后重跑，不要绕过 `--require-valid`；V3/V4/V6 不在此列（它们由 meta.json + 人工判，见 [06-analysis.md](06-analysis.md) §3） |

排障的元规则：**连续两次同根因失败 → 停手，登记 ERR 卡（G3 五步法），不要在第三次继续试。**

## 7. 收工检查

- [ ] 10 格全部有 `samples.csv` 或明确 `VOID` 原因
- [ ] 所有 `meta.json` 字段完整（[03-matrix.md](03-matrix.md) §6）
- [ ] 偏差表无空行、无"待补"
- [ ] 结果表（[08-results-template.md](08-results-template.md)）填完，且**没有任何未经测量的数字**
- [ ] 结论里没有"2000 mAh 续航粗估"这类外推（[00-protocol.md](00-protocol.md) §10）
- [ ] `runs/` 是否入库按仓库策略执行（原始数据建议入库或另存归档，二者择一并写进根 README）
- [ ] 向 PM 汇报：文件清单 + 每个数字的 `run_id` 出处 + 未验证项