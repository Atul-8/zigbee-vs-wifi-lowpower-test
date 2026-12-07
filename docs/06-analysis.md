# 06 · 分析计划

> **输入**：`runs/<run_id>/{samples.csv, samples.ingest.json, meta.json, reports/}`
> **输出**：`reports/metrics.json`（机器）+ `reports/summary.md`（人读）+ 本仓库根的汇总 `reports/summary.md`
> **铁律**：任何进入正文的数字都必须能追到某个 `run_id` 的 `metrics.json`；没有出处 = 不许写。

---

## 1. 从原始数据到指标：一条链

```
samples.csv (time_s, voltage_v, current_a)  [+ samples.ingest.json 侧车]
   │  ① 时间轴归零 → t' = t − t_start
   │  ② 裁剪：前 warmup_s（默认 180 s）丢弃；尾部不足一个周期丢弃
   │     ⚠️ 两栈预热不对称：Zigbee 固件已丢前 3 样本（窗口内本就没有），
   │        ESPHome 前 3 条真实上报落在裁剪段——裁剪对两者都执行，效果一致
   │  ③ 缺口处理：累计缺失 ≤ 10 s 可线性插值；> 10 s 判 VOID
   ▼
window (600 s) ──► ④ 积分 → Q(mAh)、E(mWh)
   │  ⑤ 计数 → n_reports（事件数）/ N_periods（= round(T/60)，归一化用）
   ▼
metrics.json  ──► ⑥ 汇总（每格 2 次 → 区间）──► summary.md
```

## 2. 指标定义与公式

设采样点 `(t_k, V_k, I_k)`，`k = 0…N−1`，窗口 `T = t_{N−1} − t_0 ≈ 600 s`。单位以 `samples.csv` 为准：**时间 s、电压 V、电流 A**（`tools/power/*` 摄入时已统一，见 `tools\power\canonical.py`）。

### 2.1 电荷与能量（梯形积分）

```
Q_mAh = ( Σ_{k=0}^{N-2} (I_k + I_{k+1}) / 2 × (t_{k+1} − t_k) ) / 3.6
E_mWh = ( Σ_{k=0}^{N-2} (V_k·I_k + V_{k+1}·I_{k+1}) / 2 × (t_{k+1} − t_k) ) / 3.6
```

单位说明：`A·s = 1 C`，1 mAh = 3.6 C ⇒ 除以 3.6 得 `mAh`；`V·A·s = 1 J`，1 mWh = 3.6 J ⇒ 除以 3.6 得 `mWh`。SI 形态：

```
Q_C = Q_mAh × 3.6
E_J = E_mWh × 3.6
```

**误差控制**：采样间隔 ≤ 1 s 时，梯形积分对"低基座 + 窄脉冲"的误差主要来自脉冲被平滑。若表计能导出 ≥ 10 kS/s 原始波形，**必须用原始波形积分**，再把结果与 1 s 聚合对比；两者差 > 5% 时以原始波形为准并在 `metrics.json` 记 `integration_source`。

### 2.2 平均电流与平均功率

```
I_avg_mA = Q_mAh × 1000 / T_s = 1000 × (∫I dt) / T     # A → mA
P_avg_mW = E_mWh × 1000 / T_s = 1000 × (∫VI dt) / T
```

`I_avg` 是**窗口平均**，不是"典型值"。若波形是"低基座 + 周期尖峰"，必须同时给 §2.4 的占比，否则单看均值会低估尖峰影响。

### 2.3 每报告能量（本实验的主指标）

```
N_periods        = round(T / 60)          # 归一化用：600 s → 10，与事件计数无关
E_per_report_mJ  = E_mJ / N_periods
Q_per_report_mAh = Q_mAh / N_periods
n_reports        = 窗口内采样事件计数    # 10–11，仅用于 V1 有效性判定
```

为什么用它当主指标：它把"上报频率"归一化掉了。两栈上报周期都是 60 s（N-02），所以 `E_per_report` 与 `I_avg` 在本实验里是**等价**的（`E_per_report_mJ = P_avg_mW × 60`），但前者在"某格少报了几条"时不会骗人——所以两者都算、都报，互相校验。

**校验式**（必须成立，否则说明积分或计数错了）：

```
abs(E_per_report_mJ − P_avg_mW × 60) / E_per_report_mJ < 0.02
```

### 2.4 低基座占比与下限估计

```
frac_below_1mA = count(I_k < 1.0) / N × 100        # %
floor_p5_mA    = 第 5 百分位电流                    # 低基座估计（对噪声稳健）
peak_mA        = max(I_k)                           # 仅当 sample_rate ≥ 10 kS/s 时报告
```

- `<1 mA 占比` 是"睡眠是否真的发生"的形状证据（[00-protocol.md](00-protocol.md) H3：两低功耗格应 > 50%）。
- `floor_p5` 比 `min(I)` 稳健：`min` 会被单点毛刺拉低。
- `peak` **只在 PPK2 原始波形下报**。1 Hz 聚合数据的 `max` 是"每秒平均值之最大者"，标注为 `peak_1s_avg_mA`，**不得**写成"峰值电流"（[04-reference-audit.md](04-reference-audit.md) R-13）。

### 2.5 派生指标（可选，必须标"派生"）

```
E_1h_nominal_mWh = P_avg_mW × 1        # 名义 1 小时能量，用于量级比较
```

**禁止**：`E_1h_nominal × 24 × 365`、"2000 mAh 可用 X 天"之类的续航外推（[00-protocol.md](00-protocol.md) §10 边界 1）。

> `tools/analyze.py` 会按 `--capacity-mah`（默认 2000）算 `endurance.hours/days` 并在 `summary.md` 打印「2000 mAh 续航粗估」。该字段**只是量级参考**：不得写进结论表，引用时必须写成"按本窗口平均电流线性外推的名义值，不构成寿命预测"。

## 3. 有效性判定：哪些自动、哪些人工

**先说清楚边界**：`tools/analyze.py` 只把 **V1（数据通路）** 和 **V2 的运行级部分** 写成代码，输出在 `metrics.json` 的 `validity.valid` / `validity.reasons[]` / `validity.checks{}`；**V3（供电路径）、V4（环境）、V6（复位/时长）它不检查**——这三项靠 `meta.json` 字段 + 人工核对。

### 3.1 自动判（`analyze.py`，退出码 3 由 `--require-valid` 触发）

| 检查名（`validity.checks`） | 判据 | 失败原因码（`validity.reasons`） | 对应契约 |
| --- | --- | --- | --- |
| `window_coverage` | 600 s 有效窗口被样本覆盖 | `window_short` | V6 时长部分 |
| `sampling_events` | 窗口内 10–11 个采样事件（4 条独立 report 帧按 2 s 聚类算 1 个） | `too_few_events` / `too_many_events` | V1 |
| `event_intervals` | 相邻采样事件 ≤ 65 s | `event_interval_too_long` | V1 |
| `baseline_current` | 基线格 `median > 10 mA` | `median_below_baseline_threshold` | V2① |
| `sleep_current` / `wake_burst` | 低功耗格 `median < 5 mA` 且 `p99 > 20 mA` | `median_above_sleep_threshold` / `no_wake_burst` | V2① |
| `meter_resolution` | 低功耗格的表计需具备 µA 分辨率 | `meter_resolution_insufficient` | V5 |
| —— | `variant` 必须是 ZB0/ESP0/ZB1/ESP1/ESP1b | `variant_unknown` | 元数据 |

### 3.2 人工判（`meta.json` + 汇总步骤）

| 判据 | 看哪里 | 谁判 |
| --- | --- | --- |
| **V3** 供电路径 | `meta.usb_off_at` 非空；窗口内 `median(I) > 0.1 mA`；接线照片 | 执行者 + 复核 |
| **V4** 环境 | `meta.env_start` / `meta.env_end`：`\|ΔT\| ≤ 1.5 °C`、`\|ΔRH\| ≤ 5 %RH` | 执行者 + 复核 |
| **V6** 复位/时长 | `meta.reboot_during_run == false`；`valid_s ≥ 590`；无 > 2 s 缺口（累计 ≤ 10 s 已插值）；协调器侧无 announce 风暴 | 执行者 + 复核 |
| **V2②** 跨格降幅 | 汇总表里低功耗格 `I_avg ≤ 0.5 ×` 同构建基线 | 复核（汇总表人工比对） |
| **V5** 上界情形 | `meter_resolution_insufficient` 时只写"低于 X µA（上界）" | 复核 |

### 3.3 设计目标（不是现状）

`tools/analyze.py` 的正确性目标见 **§8 的 A1–A6**（恒定电流积分、方波能量、预热裁剪、缺报判定、缺口插值边界、区间计算）。它们是"分析链路应当满足的性质"，**不是"已对真实数据自动判定的判据"**：真实数据的 V3/V4/V6 永远要过 §3.2 的人工步骤。

两条边界说明：

- `LIMIT:V5`（表计分辨率不足）不是作废：数据仍进表，但该格所有 µA 级结论写成"低于 X µA（表计噪声底上界）"。
- 旧的"按编号顺序自动判定 V3→V1→V6→V4→V2→V5"表述已删除：`analyze.py` 只实现 §3.1 列出的检查。

## 4. 重复与顺序的处理

### 4.1 n=2 的合并

每格两次独立运行 `r1`、`r2`，**不合并成单一数字**：

```
cell = { lo: min(v1, v2), hi: max(v1, v2), mid: (v1+v2)/2, n: 2 }
```

- 报告一律写区间 `[lo, hi]`，`mid` 只作参考并标注"两次重复的中点"。
- **禁止**计算标准差、标准误、置信区间、p 值（n=2 时这些量没有意义）。违反即视为伪造精度。

### 4.2 跨格差值

```
Δ(B−A) = [ lo(B) − hi(A),  hi(B) − lo(A) ]
```

这是**保守区间**：取两个区间端点最不利的组合。判定：

| 条件 | 写法 |
| --- | --- |
| `lo(Δ) > 0` | "B 高于 A，差值区间 `[lo, hi]`" |
| `hi(Δ) < 0` | "B 低于 A，差值区间 `[lo, hi]`"（若比的是低功耗格，写降幅时取相反数） |
| 区间跨 0 | "两次重复不足以分辨（区间跨 0），不宣称差异" |

### 4.3 顺序检验（ABBA 是否起了作用）

对每格两次运行，比较 `r1` 与 `r2`：

```
drift = |v(r1) − v(r2)| / mid
```

- `drift ≤ 10%`：视为可重复，正常进表。
- `10% < drift ≤ 25%`：在表里加注"重复间差异 X%"，结论降级为"方向性"。
- `drift > 25%`：该格不可重复 → 不参与跨格比较，写进 [07-limitations.md](07-limitations.md) 的"实测发现"。

再用序列位置做一次漂移检查：把 10 次运行的 `I_avg` 按 `seq` 排序，看是否出现单向趋势（例如后 5 次普遍高于前 5 次）。若出现单向趋势且幅度 > 10%，说明 10 次运行跨度过了环境变化 → 全部结论加"存在时间漂移"限定。

## 5. 怎么写结论

### 5.1 允许的句式

> 在 <600 s 窗口>、<n=2>、<ABBA 顺序>、<BAT 3.8 V> 条件下，<格 B> 的平均电流为 `[lo, hi]` mA，<格 A> 为 `[lo, hi]` mA；观测差 `Δ = [lo, hi]` mA（**方向**：B 低/高）。机制上可归因于 <poll 周期 / DTIM 唤醒 / 关联开销 / 帧长>，依据是 <frac_below_1mA 的对比 / 参数扫描 / 波形形状>。该结果不外推到 <其它硬件 / 长期 / 电池寿命>。

### 5.2 禁止的写法

| 禁止 | 为什么 | 改成 |
| --- | --- | --- |
| "Zigbee 比 ESPHome 省电 X%" | 跨装置普适断言 | "在本装置/本契约下，ZB1 与 ESP1 的每报告能量差为 …" |
| "低功耗只对 Wi-Fi 有效" | 把测试条件写成协议属性 | "在 <条件> 下两组均未进入预期睡眠态"（[04-reference-audit.md](04-reference-audit.md) R-14） |
| "约 15 µA，与官方一致" | 未经测量的一致性断言 | "低于表计噪声底（上界 X µA）" 或 "实测 `[lo, hi]` µA" |
| "显著降低" | n=2 无显著性可言 | "观测差 `[lo, hi]`，区间不跨 0" |
| "可运行 Y 天" | 外推 | 只给"名义 1 h 能量"，并注明不构成寿命预测 |
| "差异主要来自协议栈" | 未做因子分解 | "差异与 <可观测机制> 一致；未做因子分解，不能排除 <其它>" |

### 5.3 结论段落结构（固定四段）

1. **观测**：数字 + 区间 + 条件。
2. **有效性**：哪些判据通过、哪些 `VOID`、哪些 `LIMIT`。
3. **机制**：候选解释 + 支持它的证据 + 不能排除的替代解释。
4. **边界**：不外推到什么。

## 6. 结果表模板（汇总层）

`reports/summary.md` 的表（每格一行，区间来自两次重复）：

| 格 | n | I_avg (mA) | P_avg (mW) | E/report (mJ) | <1 mA 占比 | floor_p5 (mA) | n_reports | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ZB0 | 2 | `[lo, hi]` | `[lo, hi]` | `[lo, hi]` | `[lo, hi]%` | `[lo, hi]` | 10–11 | OK |
| ZB1 | 2 | | | | | | | |
| ESP0 | 2 | | | | | | | |
| ESP1 | 2 | | | | | | | |
| ESP1b（pilot） | 2 | | | | | | | |

差值表（只填通过有效性且非 `LIMIT:V5` 的对比）：

| 对比 | 指标 | Δ 区间 | 方向 | 是否跨 0 |
| --- | --- | --- | --- | --- |
| ESP0 − ZB0 | I_avg (mA) | | | |
| ZB1 − ZB0 | I_avg (mA) | | | |
| ESP1 − ESP0 | I_avg (mA) | | | |
| ESP1 − ZB1 | E/report (mJ) | | | |
| ESP1b − ESP1 | E/report (mJ) | | | pilot |

## 7. 原始数据归档命名

```
runs/
└── <YYYY-MM-DD>-<variant>-r<N>/          # 例：2026-12-08-zb1-r1
    ├── meta.json                          # 03-matrix §6 的字段
    ├── samples.csv                        # 规范样本 time_s,voltage_v,current_a（analyze.py 的输入）
    ├── samples.ingest.json                # 侧车：表计/采样率/覆盖率（PPK2 或 canonical 生成）
    ├── meter-export.csv                   # 表计原生导出（转换前原样保留）
    ├── timeline.txt                       # 人工时间点
    ├── deviations.md                      # 偏差记录（空也要有）
    ├── notes.md                           # 观察记录
    └── reports/
        ├── metrics.json                   # 由 analyze.py 生成
        └── summary.md                     # 单次运行的人读摘要
```

规则：

- `<variant>` 只用 `zb0|zb1|esp0|esp1|esp1b`（小写，无空格）。
- 日期用**本地日期**（与 `meta.started_at` 的日期部分一致）。
- 重跑同一格时 `r<N>` 递增，**不覆盖**旧目录；作废的运行保留目录，在 `deviations.md` 记 `VOID` 原因，并在 `meta.notes` 注明（`meta.json` 里没有 `verdict` 字段，`validity` 由 `analyze.py` 现算）。
- `samples.csv` 列名固定：`time_s, voltage_v, current_a`（见 `tools/power/canonical.py`）；时间必须**严格递增**，否则 `analyze.py` 直接报错。
- 表计原生导出命名为 `meter-export.csv`，与 `samples.csv` 并存（便于复核转换是否失真）。**不要**手工编辑 `samples.csv`。
- 归档目录一旦写入 `metrics.json` 就不再编辑（只追加 `ERR`/备注到 `deviations.md`），保证可追溯。

## 8. 分析脚本的验收

| # | 验收 | 方法 |
| --- | --- | --- |
| A1 | 恒定电流积分误差 < 0.1% | 合成 `I = 10 mA` 方波 600 s，`Q` 应为 `1.6667 mAh` |
| A2 | 方波能量误差 < 0.1% | 合成 `V=3.8, I = 0/100 mA` 各 1 s 交替，理论 `E` 已知 |
| A3 | 预热裁剪正确 | 合成数据前 180 s 为 100 mA、后 600 s 为 10 mA；`I_avg` 必须 ≈ 10 mA（只验**裁剪逻辑**；真实数据里两栈预热机制不同，见 [02-controlled-variables.md](02-controlled-variables.md) §2.5） |
| A4 | 缺报判定正确 | 构造 9 次上报 → `VOID:V1` |
| A5 | 缺口插值边界 | 缺口 9 s → 插值通过；缺口 11 s → `VOID:V6` |
| A6 | 区间计算 | `v1=1, v2=3` → `lo=1, hi=3`；`A=[1,2], B=[5,6]` → `Δ=[3,5]` |

任一项失败 → 先修脚本，不许"手算补上"。

相关：[00-protocol.md](00-protocol.md) §9 统计口径、[07-limitations.md](07-limitations.md)、[08-results-template.md](08-results-template.md)。