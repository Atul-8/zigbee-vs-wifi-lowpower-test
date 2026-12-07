# 功耗计量与分析工具链（tools/）

把各种电流表导出数据规整成统一 CSV，按 10 min 有效窗口（前 180 s 预热不计）
统计电流/电荷/能量，并做**采样事件连续性**与**有效性判定**，产出
`metrics.json` 与 `summary.md`。

本工具链只做数据处理，不接触固件；所有结论必须来自真实导出数据。
当前环境**没有实测过任何表计**：PPK2 适配器未在硬件上验证（见下文限制），
仓库内所有示例数字均来自 `synthetic.py` 的解析合成波形。

## 文件

| 文件 | 作用 |
| --- | --- |
| `tools/power/canonical.py` | 规范 CSV 定义 + 通用摄入 CLI（流式、单位换算、时间戳单调性、缺失/NaN 报错） |
| `tools/power/ppk2.py` | Nordic PPK2 适配器（`ppk2_api` 惰性导入，未在硬件验证） |
| `tools/power/iotpower_cc.py` | 合宙 IoT Power CC 导出 CSV 适配器（列名映射、1 Hz 聚合告警） |
| `tools/analyze.py` | 单 run 分析：窗口、指标、有效性、`metrics.json` + `summary.md`（可选图） |
| `tools/reports_check.py` | `reports.csv` 连续性独立校验（被 `analyze` 复用） |
| `tools/synthetic.py` | 解析可算的合成波形，生成 run 目录，打印理论电荷/能量 |
| `tools/tests/test_analyze.py` | `unittest` 用例（不依赖 pytest，fixtures 全在临时目录生成） |

## 规范 CSV

一个 run 目录：

```
run/
├── samples.csv        # 必备：表计采样
├── meta.json          # 必备：variant/replicate/meter/supply_v/window/notes
├── reports.csv        # 校验采样节律用（每采样事件一行，见下）
└── samples.ingest.json # 摄入适配器自动生成的溯源文件（可选）
```

`samples.csv`（UTF-8，逗号分隔，首行表头，列顺序可不同但名字必须在）：

```csv
time_s,voltage_v,current_a
0.000000,3.000000,0.000050000
0.000100,3.000000,0.080050000
```

- `time_s`：相对录制起点的秒数（摄入默认把首行归零，`--no-normalize` 保留原始原点）
- `voltage_v`：伏特；`current_a`：安培
- 时间戳必须严格递增，NaN/空值/短行一律报错，**绝不静默填零**

`meta.json` 关键字段：

```json
{
  "variant": "ZB1",              // ZB0/ZB1/ESP0/ESP1/ESP1b
  "replicate": 1,
  "meter": "ppk2",               // ppk2 | ina228 | iotpower_cc
  "supply_v": 3.0,
  "window_start_s": 180.0,       // 可省略：省略则默认去掉 180 s 预热取 600 s
  "window_end_s": 780.0,
  "epoch_start_s": 1796601600.0, // reports.csv 用绝对 epoch 时必填
  "notes": "..."
}
```

## 通用摄入

```bash
# 任意表计导出 → 规范 CSV（单位、分隔符、表头都可指定）
python -m tools.power.canonical --in raw.csv --out run/samples.csv \
    --time-col "Time (ms)" --voltage-col Voltage --current-col Current \
    --time-unit ms --current-unit uA --voltage-unit V
```

- 支持逗号/分号/制表符（自动探测）、`#` 与 `//` 注释行、有/无表头
- 列可用表头名或 0 基序号指定；单位支持 `s|ms|us`、`V|mV|uV`、`A|mA|uA|nA`
- 单遍流式处理：10 kHz × 600 s（约 6 M 行）内存占用恒定，耗时为几十秒量级
- 溯源写 `<outstem>.ingest.json`，**不会**覆盖 run 的 `meta.json`
- 报错示例：`raw.csv:3: current (column 2) is NaN/Inf: 'nan'; refusing to substitute zero`

## 表计适配

| 表计 | 分辨率/采样 | 入口 | 状态 |
| --- | --- | --- | --- |
| Nordic PPK2 | µA 级，10 kHz 流 | `python -m tools.power.ppk2`（需 `pip install ppk2-api`） | 适配器**未在硬件上验证** |
| TI INA228 | 20-bit ADC，µA 级需合适分流/增益 | `tools/power/canonical.py`（导出按列/单位映射） | 未实测 |
| 合宙 IoT Power CC | 固件 10 kHz，但 PC 导出常见 1 Hz 聚合 | `python -m tools.power.iotpower_cc` | 仅 mA 级对照 |

PPK2 说明：`ppk2_api` 是 GPL-2.0 的可选运行期依赖（不随本仓库分发），
`pip install ppk2-api` 后由本适配器惰性导入；缺库时给出安装/用法提示而不是伪造数据。
抓取写 `samples.csv` + `samples.ingest.json`，并记录 `coverage_ratio`
（实收样本 / 期望样本），低于 0.98 会告警——PPK2 主机轮询慢会丢样本。
**上表前必须用已知负载与官方 nRF Connect Power Profiler 交叉核对。**

CC 说明：导出若是 1 Hz 聚合（适配器按时间步长自动识别并写入
`aggregation: "1hz"`），峰值会被抹平、µA 级睡眠电流无法分辨，**只能做 mA 级对照**；
用它分析 ZB1/ESP1 会直接判 `meter_resolution_insufficient`。

## reports.csv 与采样事件

约定：**每采样事件一行**，建议只导出 `temperature` 实体。若导出含多实体
（Zigbee 每个 BME680 样本会发 4 条属性报告），分析时按时间聚类去重：
同一 `2 s` 窗口内的多行算 **1 次采样事件**（`--cluster-gap` 可调）。

列支持 `timestamp_iso`（ISO 8601，必须带时区）或 `epoch_s`；用绝对 epoch 时
`meta.json` 需给 `epoch_start_s`，否则报错而不是猜。

有效性判定（默认门槛，与实验协议一致）：

| 检查 | 通过条件 |
| --- | --- |
| 窗口覆盖 | 采样覆盖 600 s 有效窗口 |
| 采样事件数 | 窗口内 **10–11** 个事件（缺 1 个仍 pass，缺 2 个即 invalid） |
| 事件间隔 | 相邻事件 **≤ 65 s**（中间缺 1 个形成 120 s 空洞 → invalid） |
| 基线变体（ZB0/ESP0） | 中位电流 > 10 mA |
| 低功耗变体（ZB1/ESP1/ESP1b） | 中位电流 < 5 mA 且 p99 > 20 mA（有唤醒突发） |
| 表计分辨率 | 低功耗变体需要 µA 级表计（CC 判 invalid） |

独立校验：

```bash
python tools/reports_check.py --reports run/reports.csv          # 默认 10–11 事件门槛；9 个事件 → 退出码 1
python tools/reports_check.py --reports run/reports.csv \
    --window-start 175 --window-end 775                          # 文件含预热事件时，按首个报告起算裁窗口
python tools/reports_check.py --reports run/reports.csv --json   # 机读
```

注意：独立 CLI 默认按“文件就是 600 s 窗口”判定，事件数门槛 **始终生效**；
`--window-start/--window-end` 以 **首个报告时间** 为原点（单独一个 `reports.csv`
不知道录制起点），`tools/analyze.py` 里的窗口则相对录制起点。

## 10 min 采集流程

1. 每格录制 **780 s**（180 s 预热 + 600 s 有效窗口）；`meta.json` 写
   `window_start_s: 180`, `window_end_s: 780`（或省略，让分析按默认裁剪）。
2. 每个变体重复 **2 次**（`replicate: 1/2`），记录 `meter`、`supply_v` 与 `notes`。
3. 表计优先级：PPK2（µA 级）→ INA228 → IoT Power CC（仅 mA 级对照）。
4. 导出/抓取后摄入成 `samples.csv`，导出 `reports.csv`（单实体）。
5. 分析：

```bash
python tools/analyze.py --run run/            # 写 metrics.json + summary.md
python tools/analyze.py --run run/ --plot     # 另出 current_vs_time.png（需 matplotlib）
python tools/analyze.py --run run/ --require-valid   # 无效时退出码 3
```

窗口规则：优先 `meta.window_start_s/window_end_s`；否则去掉 180 s 预热取 600 s；
窗口不足 600 s 直接报错（探索性分析可显式调小 `--window-s`）。

指标：电流 mean/min/max/p50/p95/p99、电压均值、电荷 ∫I dt（mAh）、
能量 ∫V·I dt（mWh，梯形积分）、峰值、<1 mA 时间占比、采样事件数与间隔、
每采样事件能量（mJ/event）、2000 mAh 续航粗估（理想电池、无 DC-DC 损耗、
电流恒为窗口均值，仅量级参考）。

## 合成数据与测试

```bash
python tools/synthetic.py --out %TEMP%\expdemo                 # 1 kHz，780 s
python tools/synthetic.py --out %TEMP%\expdemo10k --rate 10000 # 10 kHz，约 7.8 M 行
python tools/analyze.py --run %TEMP%\expdemo
python -m unittest tools.tests.test_analyze -v
python -m unittest discover -s tools/tests -v                 # 整个 tools/tests
```

合成波形（解析可算，无噪声）：50 µA 基座 + 每 60 s 一次 2 s@80 mA 无线唤醒
+ 每 60 s 一次 150 ms@12 mA 加热脉冲，3.0 V 恒压。窗口 180–780 s 时理论电荷
1.648 C（0.457778 mAh）、能量 4.944 J（1.373333 mWh），单测要求误差 < 0.1%；
1 kHz 与 10 kHz 同一波形的实测能量差为 0.000000 %。

## 已知限制

- **PPK2 适配器未在硬件上验证**：只做过接口层校验（缺库提示、参数检查），
  抓取路径需实机核对；样本时间戳按 `序号 / 采样率` 推算，丢样本靠
  `coverage_ratio` 才看得出来。
- **CC 1 Hz 聚合**：峰值被低估、µA 睡眠不可分辨，低功耗变体一律判 invalid。
- **INA228**：本仓库只提供通用摄入路径，未内置寄存器级驱动/未实测。
- 续航粗估假设很宽松（见 `summary.md` 假设小节），不能当选型依据。
- 若 `samples.csv` 起点不是 0，窗口按“相对录制起点”解释并给出 warning。
- matplotlib 未安装时 `--plot` 只告警跳过，不影响指标输出。

## 第三方与许可

- `ppk2-api`（<https://github.com/IRNAS/ppk2-api-python>，GPL-2.0）——
  可选运行期依赖，不随本仓库分发；仅在用户显式调用 PPK2 适配器时导入。
- 合宙 IoT Power CC 资料：<https://wiki.luatos.com/iotpower/cc/index.html>
  （导出格式随客户端版本变化，未知表头请用 `--time-col/--voltage-col/--current-col` 覆盖）。
- `numpy`、`matplotlib` 均为可选：numpy 缺席时百分位走直方图近似，
  matplotlib 缺席时跳过绘图。