# docs/ 导航

本目录是 **Zigbee（XIAO ESP32-C5 sleepy ED）vs ESPHome（Wi-Fi light sleep）功耗对比实验**的协议与执行文档集。

> **状态声明**：截至 2026-12-08，六例已全部上板实测（600 s 采集），结果见 [RESULTS-ALL.md](RESULTS-ALL.md)（中文）/ [RESULTS-ALL.en.md](RESULTS-ALL.en.md)（English）。以下 00–08 是设计契约文档；结果以 RESULTS-ALL 为准。

---

## 1. 三条阅读路径

**A. 只想搞清"这实验怎么设计的"（15 min）**

1. [00-protocol.md](00-protocol.md) —— 研究问题、假设、2×2 + pilot、ABBA 顺序、判据、结论边界
2. [04-reference-audit.md](04-reference-audit.md) —— 为什么这些规则必须这么写（前车之鉴）

**B. 要动手跑（1 h 准备 + 2.5 h 执行）**

1. [01-hardware.md](01-hardware.md) —— 接线、电源路径、表计选型（**先看 §3.3 的 375 µA vs 15 µA**）
2. [03-matrix.md](03-matrix.md) —— 五个变体的配置差异、运行顺序、前置检查、元数据字段
3. [05-runbook.md](05-runbook.md) —— 逐步流程 + 可复制命令 + 排障表
4. [08-results-template.md](08-results-template.md) —— 边跑边填

**C. 要复核数据/写结论**

1. [02-controlled-variables.md](02-controlled-variables.md) —— 哪些变量真的控住了，哪些只是"披露"
2. [06-analysis.md](06-analysis.md) —— 公式、有效性判定、区间口径、结论写法
3. [07-limitations.md](07-limitations.md) —— 每条结论必须附带的限定
4. [08-results-template.md](08-results-template.md) §9 —— 结论草稿区（含必抄的边界段）

## 2. 文件清单

| 文件 | 内容 | 读者 | 状态 |
| --- | --- | --- | --- |
| [00-protocol.md](00-protocol.md) | 研究问题、假设 H1–H4、数值契约 N-01…N-16、2×2+pilot 设计、ABBA 顺序、有效性判据 V1–V6、偏差表、统计口径、结论边界 | 所有人 | 契约 |
| [01-hardware.md](01-hardware.md) | 物料、I2C 接线（SDA=GPIO10/SCL=GPIO9/0x76）、电源路径（3.8 V→BAT+/BAT−，USB 断开）、表计选项与分辨率、接地/线材/位置、安全 | 执行者 | 契约（接线沿用参考工程实测） |
| [02-controlled-variables.md](02-controlled-variables.md) | 22 项受控变量逐项表 + 4 类"无法完全等同"的机制差异 + 披露纪律 | reviewer / 执行者 | 契约 |
| [03-matrix.md](03-matrix.md) | 五变体定义、sdkconfig/YAML 差异、预期功耗机制、10 次运行顺序、每格前置检查、`meta.json` 字段 | 执行者 / 固件 | 契约（配置未编译验证） |
| [04-reference-audit.md](04-reference-audit.md) | 参考工程 20 条原则性错误，逐条 `file:line` 证据 + 本仓库规避映射 | reviewer | 已核对行号 |
| [05-runbook.md](05-runbook.md) | 前置、单格流程 A–H、命令速查、排障表 T1–T8、收工检查 | 执行者 | 契约（命令未端到端跑通） |
| [06-analysis.md](06-analysis.md) | 指标公式、有效性代码化、n=2 区间口径、结论写法、结果表模板、归档命名 | 分析者 | 契约 |
| [07-limitations.md](07-limitations.md) | L-01…L-10 局限性及其如何进入结论 | 所有人 | 契约 |
| [08-results-template.md](08-results-template.md) | 10 行运行记录、环境记录、有效性勾选、指标与区间、偏差表、作废区、结论草稿、签核 | 执行者 | 空模板 |
| `README.md`（本文） | 导航与阅读顺序 | 所有人 | — |

## 3. 编号约定（跨文档引用用）

| 前缀 | 含义 | 定义处 |
| --- | --- | --- |
| `N-01…N-16` | 数值契约（采样/上报/窗口/电源/环境…） | [00-protocol.md](00-protocol.md) §3 |
| `H1…H4` | 假设 | [00-protocol.md](00-protocol.md) §2 |
| `V1…V6` | 有效性判据 | [00-protocol.md](00-protocol.md) §7 |
| `CV-01…CV-22` | 受控变量条目 | [02-controlled-variables.md](02-controlled-variables.md) §1 |
| `R-01…R-20` | 参考工程错误条目 | [04-reference-audit.md](04-reference-audit.md) §1 |
| `L-01…L-10` | 局限性条目 | [07-limitations.md](07-limitations.md) §1 |
| `T1…T8` | 排障条目 | [05-runbook.md](05-runbook.md) §6 |

引用写法：`见 [00-protocol.md](00-protocol.md) §3 N-09`。

## 4. 与仓库其它部分的关系

- **单一事实源**：仓库根 `experiment.yaml`（**已落盘**，schema_version 1）。本目录文档必须与它逐项一致；冲突时以 `experiment.yaml` 为准并回改文档。
  机器校验：`python tools\check_parity.py` → **22 项 PASS**（2026-12-07 10:53 实测，覆盖生成物一致性、BME680 参数、ZB0/ZB1 sdkconfig、ESP0/ESP1/ESP1b 策略、CPU 频率、keep_alive、AP/DTIM）。
- **固件**：`firmware-zigbee/`（ZB0/ZB1 两变体，`build.sh`/`build.ps1` 一键编译）、`firmware-esphome/`（`variants/esp0-baseline.yaml`、`esp1-light-sleep.yaml`、`esp1b-deep-sleep.yaml`、`debug-usb-logs.yaml`）；生成物 `main/experiment_config.h`、`packages/experiment.generated.yaml` 由 `tools/gen_configs.py` 产出。
- **工具**（全部已落地）：
  - 配置链：`tools/gen_configs.py`、`tools/check_parity.py`、`firmware-esphome/scripts/check_variants.py`
  - 计量摄入：`tools/power/ppk2.py`、`tools/power/iotpower_cc.py`、`tools/power/canonical.py`（统一产出 `samples.csv` + `samples.ingest.json`）
  - 分析：`tools/analyze.py`、`tools/reports_check.py`、`tools/synthetic.py`
  - 采集入口是 `python -m tools.power.ppk2`（或厂商上位机导出 + `canonical` 摄入），没有额外的采集封装脚本

## 5. 哪些内容"已验证"、哪些"待验证"

| 内容 | 状态 | 依据 |
| --- | --- | --- |
| 参考工程的错误条目与行号 | ✅ 已核对 | 逐条 `Select-String` + 编辑器跳转（[04-reference-audit.md](04-reference-audit.md) §4） |
| I2C 接线（GPIO10/9、0x76、chip id 0x61） | ✅ 参考工程实测记录 | 其 `docs/hardware.md`（2026-12-04） |
| XIAO 深睡电流 375 µA（USB）/ 15 µA（BAT） | ✅ 官方规格（Typ.，非本装置实测） | Seeed 产品规格表，链接见 [01-hardware.md](01-hardware.md) §3.3 |
| USB-Serial/JTAG 阻断 light sleep | ✅ 有源码证据（IDF v6.1） | 参考工程 `docs/power-comparison-2026-12-06.md:114-132` |
| ESPHome 四配置（ESP0/ESP1/ESP1b/debug） | ✅ 已通过 ESPHome 2026.11.2 `esphome config` | `firmware-esphome/variants/*.yaml` |
| Zigbee 固件能否构建 | ✅ 已编译（`build.sh` ZB0/ZB1，ESP-IDF v6.1） | 见 [RESULTS-ALL.md](RESULTS-ALL.md) |
| `tools/gen_configs.py` / `check_parity.py`（静态校验） | ✅ `check_parity.py` 23 项 PASS | 见 [RESULTS-ALL.md](RESULTS-ALL.md) |
| 本装置的电流/能量数字 | ✅ 六例 600 s 实测 | [RESULTS-ALL.md](RESULTS-ALL.md) |

## 6. 改文档的规矩

1. 改**契约值**（N-xx）→ 全套 10 次重跑（[00-protocol.md](00-protocol.md) §11）。
2. 改**判据阈值**（V1–V6）→ 只能在看到数据前改；看到后改要在偏差表登记并降级结论。
3. 新增引用 → 必须能追到 `file:line` 或 `run_id`。
4. 文档间交叉链接只允许**相对路径**，提交前跑一次链接检查（见 §7）。

## 7. 提交前自检

```powershell
# 1) 相对链接与标题锚点检查（临时脚本，不入库）
python "$env:TEMP\check_docs_links.py"

# 2) 数值一致性：契约表与 experiment.yaml
python tools\check_parity.py

# 3) 文档里不许出现"已实测/已验证"却无出处的句子
Select-String -Path docs\*.md -Pattern "已实测|已验证|实测值" | Select-Object Path,LineNumber,Line
```

第 3 条的命令是**自查手段**：命中后逐条确认旁边是否有 `run_id` 或 `file:line`，没有就删掉或改成"待验证"。